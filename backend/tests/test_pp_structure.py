import json
import sys
from pathlib import Path

from app.pipeline.models import RenderedPage
from app.pipeline.pp_structure import (
    PPStructureV3Analyzer,
    install_modelscope_stub,
    parse_pp_structure_page,
)


def _block(
    label: str,
    bbox: list[int],
    content: str = "",
    order: int | None = 0,
) -> dict:
    block = {
        "block_label": label,
        "block_content": content,
        "block_bbox": bbox,
        "block_id": order,
    }
    # ``None`` models a detector without reading order (PP-DocLayout_plus-L),
    # which makes the parser fall back to its geometric heuristic.
    if order is not None:
        block["block_order"] = order
    return block


def test_pp_structure_parser_maps_content_and_discards_page_numbers():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("number", [480, 1320, 520, 1340], "1", 0),
            _block("doc_title", [80, 60, 920, 120], "Paper Title", 1),
            _block("paragraph_title", [80, 160, 500, 200], "Introduction", 2),
            _block("text", [80, 220, 920, 320], "Paper body.", 3),
            _block("formula", [250, 360, 750, 430], r"E=mc^2", 4),
            _block(
                "table",
                [80, 500, 920, 700],
                "<table><tr><td>Should not translate</td></tr></table>",
                5,
            ),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == [
        "title",
        "heading",
        "text",
        "formula",
        "table",
    ]
    assert regions[2].text == "Paper body."
    assert regions[3].text == r"$$E=mc^2$$"
    assert regions[4].text is None


def test_pure_layout_parser_keeps_empty_text_regions_for_xiaomi_ocr():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("text", [80, 100, 920, 180], "", 0),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [(region.kind, region.text) for region in regions] == [("text", None)]


def test_pp_structure_parser_keeps_only_complete_figure_crop():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("image", [100, 100, 900, 700], order=0),
            _block("image", [180, 180, 480, 620], order=1),
            _block("image", [520, 180, 820, 620], order=2),
            _block("image", [10, 10, 35, 30], order=3),
            _block("figure_table_chart_title", [100, 720, 500, 750], "Figure 1", 4),
        ],
    }

    regions = parse_pp_structure_page(page)
    figures = [region for region in regions if region.kind == "figure"]

    assert len(figures) == 1
    assert figures[0].bbox == (100.0, 100.0, 900.0, 700.0)


def test_pp_structure_parser_merges_adjacent_figure_panels():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("image", [80, 100, 470, 500], order=0),
            _block("image", [500, 100, 920, 500], order=1),
            _block("figure_table_chart_title", [80, 520, 400, 550], "Figure 2", 2),
        ],
    }

    regions = parse_pp_structure_page(page)
    figures = [region for region in regions if region.kind == "figure"]

    assert len(figures) == 1
    assert figures[0].bbox == (80.0, 100.0, 920.0, 500.0)


def test_pp_structure_parser_merges_vertically_adjacent_tables():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("table", [160, 200, 840, 500], order=0),
            _block("table", [165, 530, 842, 760], order=1),
            _block("text", [80, 800, 920, 860], "Table notes", 2),
        ],
    }

    regions = parse_pp_structure_page(page)
    tables = [region for region in regions if region.kind == "table"]

    assert len(tables) == 1
    assert tables[0].bbox == (160.0, 200.0, 842.0, 760.0)


def test_table_crop_stops_before_overlapping_notes():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("table", [100, 200, 900, 700], order=0),
            _block("text", [110, 680, 890, 780], "Notes below table", 1),
        ],
    }

    regions = parse_pp_structure_page(page)
    table = next(region for region in regions if region.kind == "table")

    assert table.crop_bbox is not None
    assert table.crop_bbox[3] <= 680


def test_single_column_table_crop_includes_caption_and_stops_before_notes():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("figure_title", [300, 150, 700, 180], "", 0),
            _block("table", [100, 200, 900, 700], "", 1),
            _block("text", [110, 720, 890, 800], "", 2),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["table", "text"]
    table = regions[0]
    assert table.crop_bbox is not None
    assert table.crop_bbox[1] <= 150
    assert table.crop_bbox[3] <= 720


def test_table_prefers_caption_above_over_mislabeled_notes_below():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("figure_title", [200, 100, 800, 130], "", 0),
            _block("table", [100, 160, 900, 600], "", 1),
            _block("figure_title", [110, 610, 890, 680], "", 2),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["table", "caption"]
    table = regions[0]
    assert table.crop_bbox is not None
    assert table.crop_bbox[1] <= 100
    assert table.crop_bbox[3] <= 610


def test_single_column_figure_crop_includes_caption():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("image", [100, 100, 900, 600], "", 0),
            _block("figure_title", [250, 620, 750, 650], "", 1),
            _block("text", [80, 680, 920, 760], "", 2),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["figure", "text"]
    figure = regions[0]
    assert figure.crop_bbox is not None
    assert figure.crop_bbox[3] >= 650
    assert figure.crop_bbox[3] <= 680


def test_inline_formulas_inside_caption_stay_in_the_figure_crop():
    page = {
        "width": 1530,
        "height": 1980,
        "parsing_res_list": [
            _block("chart", [187, 522, 1322, 946], order=0),
            _block("figure_title", [171, 965, 1350, 1042], order=1),
            _block("formula", [622, 992, 807, 1017], order=2),
            _block("formula", [1034, 992, 1138, 1018], order=3),
            _block("formula", [174, 994, 234, 1014], order=4),
            _block("text", [169, 1097, 1351, 1231], order=5),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["figure", "text"]
    figure = regions[0]
    assert figure.crop_bbox is not None
    assert figure.crop_bbox[3] >= 1042
    assert getattr(figure, "crop_mask_bboxes", ()) == ()


def test_display_formula_below_caption_is_kept():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("image", [100, 100, 900, 500], "", 0),
            _block("figure_title", [250, 520, 750, 560], "", 1),
            _block("formula", [300, 600, 700, 660], "", 2),
            _block("text", [80, 680, 920, 760], "", 3),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["figure", "formula", "text"]


def test_side_by_side_table_includes_caption_and_masks_notes():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("text", [610, 180, 930, 690], "", None),
            _block("table", [100, 210, 590, 700], "", None),
            _block("figure_title", [300, 120, 900, 160], "", None),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["table", "text"]
    table = regions[0]
    assert table.crop_bbox is not None
    assert table.crop_bbox[1] <= 120
    assert table.crop_bbox[2] >= 900
    assert (610.0, 180.0, 930.0, 690.0) in getattr(
        table,
        "crop_mask_bboxes",
        (),
    )


def test_side_by_side_table_masks_notes_even_when_caption_is_close():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("figure_title", [300, 180, 900, 195], "", 0),
            _block("text", [610, 180, 930, 690], "", 1),
            _block("table", [100, 210, 590, 700], "", 2),
        ],
    }

    regions = parse_pp_structure_page(page)
    table = next(region for region in regions if region.kind == "table")

    assert table.crop_bbox is not None
    assert table.crop_bbox[1] <= 180
    assert (610.0, 180.0, 930.0, 690.0) in getattr(
        table,
        "crop_mask_bboxes",
        (),
    )


def test_table_is_ordered_before_right_side_notes():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("text", [610, 190, 930, 690], "Right-side table notes", None),
            _block("table", [100, 210, 590, 690], order=None),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["table", "text"]
    assert regions[1].text == "Right-side table notes"


def test_two_column_body_is_ordered_left_before_right():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("doc_title", [80, 40, 920, 100], "Paper title", None),
            _block("text", [80, 180, 470, 340], "Left top", None),
            _block("text", [530, 180, 920, 340], "Right top", None),
            _block("text", [80, 360, 470, 620], "Left bottom", None),
            _block("text", [530, 360, 920, 620], "Right bottom", None),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.text for region in regions] == [
        "Paper title",
        "Left top",
        "Left bottom",
        "Right top",
        "Right bottom",
    ]


def test_v4_reading_order_overrides_column_heuristic():
    # The model interleaves the columns (a full-width note sits in between),
    # which the geometric heuristic would never produce.
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("text", [80, 180, 470, 340], "Left top", 0),
            _block("text", [530, 180, 920, 340], "Right top", 1),
            _block("text", [80, 620, 920, 700], "Full width note", 2),
            _block("text", [80, 360, 470, 600], "Left bottom", 3),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.text for region in regions] == [
        "Left top",
        "Right top",
        "Full width note",
        "Left bottom",
    ]


def test_v4_inline_formula_boxes_are_dropped():
    # V4 cuts $x_i$ out of the paragraph into its own box, but the text box
    # still covers the line: keeping it would OCR and translate it twice.
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("text", [80, 200, 920, 260], "where the token is", 0),
            _block("inline_formula", [420, 210, 500, 250], r"x_i", 1),
            _block("display_formula", [200, 300, 700, 360], r"y = 2x", 2),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["text", "formula"]
    assert regions[1].text == "$$y = 2x$$"


def test_v4_display_formula_absorbs_its_number():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("display_formula", [200, 300, 700, 360], r"y = 2x", 0),
            _block("formula_number", [880, 320, 930, 350], "(3)", 1),
            _block("text", [80, 400, 920, 460], "Body", 2),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["formula", "text"]
    assert regions[0].bbox == (200.0, 300.0, 930.0, 360.0)


def test_v4_extra_labels_are_mapped_or_ignored():
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("vertical_text", [80, 100, 140, 400], "竖排文字", 0),
            _block("vision_footnote", [200, 500, 700, 540], "note", 1),
            _block("formula_number", [880, 620, 930, 650], "(4)", 2),
            _block("text", [80, 700, 920, 760], "Body", 3),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["text", "caption", "text"]


def test_v4_places_unordered_visuals_between_ordered_text():
    # V4 only orders text-like blocks: without the geometric slot the table
    # would be pushed to the end of the page.
    page = {
        "width": 1000,
        "height": 1400,
        "parsing_res_list": [
            _block("table", [80, 660, 920, 1080], None),
            _block("text", [80, 1100, 920, 1200], "After table", 1),
            _block("text", [80, 1250, 920, 1350], "Last", 2),
            _block("text", [80, 200, 920, 300], "Before table", 0),
        ],
    }

    regions = parse_pp_structure_page(page)

    assert [region.kind for region in regions] == ["text", "table", "text", "text"]
    assert [region.text for region in regions] == [
        "Before table",
        None,
        "After table",
        "Last",
    ]


def test_pp_structure_worker_can_avoid_modelscope_torch_import(monkeypatch):
    monkeypatch.delitem(sys.modules, "modelscope", raising=False)

    install_modelscope_stub()

    assert "modelscope" in sys.modules
    assert not hasattr(sys.modules["modelscope"], "torch")


def test_pp_structure_analyzer_runs_in_isolated_paper2trans_subprocess(
    monkeypatch,
    tmp_path: Path,
):
    page_path = tmp_path / "page.png"
    page_path.write_bytes(b"image")
    page = RenderedPage(1, page_path, 1000, 1400, "")
    captured: dict = {}
    payload = {
        "1": {
            "width": 1000,
            "height": 1400,
            "parsing_res_list": [
                _block("text", [80, 100, 920, 180], "PP-Structure text", 0)
            ],
        }
    }

    class Completed:
        returncode = 0
        stdout = "PAPERTRANS_PP_STRUCTURE_JSON:" + json.dumps(payload)
        stderr = ""

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs["env"]
        captured["timeout"] = kwargs["timeout"]
        return Completed()

    monkeypatch.setattr("app.pipeline.pp_structure.subprocess.run", fake_run)

    detected = PPStructureV3Analyzer(device="cpu").detect_pdf(tmp_path / "source.pdf", [page])

    assert detected[1][0].text == "PP-Structure text"
    assert captured["command"][1:3] == ["-m", "app.pipeline.pp_structure_worker"]
    assert captured["env"]["PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT"] == "False"
    assert captured["env"]["CUDA_VISIBLE_DEVICES"] == "-1"
    assert captured["timeout"] == 7200


def test_pp_structure_analyzer_keeps_cuda_visible_for_gpu(monkeypatch, tmp_path: Path):
    page_path = tmp_path / "page.png"
    page_path.write_bytes(b"image")
    page = RenderedPage(1, page_path, 1000, 1400, "")
    captured: dict = {}
    payload = {
        "1": {
            "width": 1000,
            "height": 1400,
            "parsing_res_list": [],
        }
    }

    class Completed:
        returncode = 0
        stdout = "PAPERTRANS_PP_STRUCTURE_JSON:" + json.dumps(payload)
        stderr = ""

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs["env"]
        return Completed()

    monkeypatch.setattr("app.pipeline.pp_structure.subprocess.run", fake_run)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)

    PPStructureV3Analyzer(device="gpu:0").detect_pdf(tmp_path / "source.pdf", [page])

    assert captured["command"][-1] == "gpu:0"
    assert captured["env"].get("CUDA_VISIBLE_DEVICES") != "-1"
