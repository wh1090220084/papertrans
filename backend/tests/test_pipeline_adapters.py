import json
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from app.pipeline.layout import DocLayoutDetector, LocalModelError, NativeLayoutExtractor
from app.pipeline.models import LayoutRegion, RenderedPage
from app.pipeline.ocr import OcrTask, XiaomiOcrEngine, crop_region_for_ocr
from app.pipeline.pdf import PdfRenderer


def _make_pdf(path: Path) -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "Fixture paper", fontsize=18)
    document.save(path)
    document.close()


def test_renders_pdf_pages_to_images(tmp_path: Path):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)

    pages = PdfRenderer(dpi=180).render(pdf_path, tmp_path / "rendered")

    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert pages[0].image_path.exists()
    assert pages[0].width > 0
    assert pages[0].height > 0
    assert "Fixture paper" in pages[0].text


def test_renderer_reuses_valid_manifest_without_reopening_pdf(
    tmp_path: Path,
    monkeypatch,
):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)
    renderer = PdfRenderer(dpi=120)
    first = renderer.render(pdf_path, tmp_path / "rendered")

    def fail_open(*_args, **_kwargs):
        raise AssertionError("valid render cache must not reopen the PDF")

    monkeypatch.setattr("app.pipeline.pdf.pymupdf.open", fail_open)
    second = renderer.render(pdf_path, tmp_path / "rendered")

    assert second == first
    assert (tmp_path / "rendered" / "manifest.json").is_file()


def test_renderer_regenerates_after_manifest_corruption(tmp_path: Path):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)
    output_dir = tmp_path / "rendered"
    renderer = PdfRenderer(dpi=120)
    renderer.render(pdf_path, output_dir)
    (output_dir / "manifest.json").write_text("broken", encoding="utf-8")

    pages = renderer.render(pdf_path, output_dir)

    assert pages[0].image_path.is_file()
    assert json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))


def test_renderer_regenerates_empty_manifest_page_list(tmp_path: Path):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)
    output_dir = tmp_path / "rendered"
    renderer = PdfRenderer(dpi=120)
    first = renderer.render(pdf_path, output_dir)
    manifest_path = output_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["pages"] = []
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    pages = renderer.render(pdf_path, output_dir)

    assert len(pages) == len(first) == 1


def test_renderer_regenerates_page_when_cached_image_content_changes(tmp_path: Path):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)
    output_dir = tmp_path / "rendered"
    renderer = PdfRenderer(dpi=120)
    pages = renderer.render(pdf_path, output_dir)
    Image.new("RGB", (pages[0].width, pages[0].height), "black").save(
        pages[0].image_path
    )

    rerendered = renderer.render(pdf_path, output_dir)

    with Image.open(rerendered[0].image_path) as image:
        assert image.getpixel((0, 0)) == (255, 255, 255)


def test_layout_and_ocr_adapters_expose_testable_contracts(tmp_path: Path):
    class FakeLayout:
        def detect(self, page: RenderedPage) -> list[LayoutRegion]:
            assert page.page_number == 1
            return [LayoutRegion(kind="text", bbox=(1, 2, 30, 40), confidence=0.9)]

    class FakeOcr:
        def recognize(self, page_image: Path, region: LayoutRegion) -> str:
            assert page_image.exists()
            assert region.kind == "text"
            return "Fixture text"

    page_image = tmp_path / "page.png"
    page_image.write_bytes(b"not-used")
    page = RenderedPage(page_number=1, image_path=page_image, width=100, height=200, text="")
    regions = FakeLayout().detect(page)

    assert regions[0].kind in {
        "title",
        "text",
        "caption",
        "figure",
        "table",
        "formula",
        "reference",
    }
    assert FakeOcr().recognize(page_image, regions[0]) == "Fixture text"


def test_missing_model_paths_fail_clearly(tmp_path: Path):
    missing_layout = tmp_path / "missing-layout.pt"
    missing_ocr = tmp_path / "missing-ocr"

    with pytest.raises(LocalModelError):
        DocLayoutDetector(missing_layout)
    with pytest.raises(LocalModelError):
        XiaomiOcrEngine(missing_ocr)


def test_ocr_crop_masks_excluded_visual_regions(tmp_path: Path):
    page_image = tmp_path / "page.png"
    image = Image.new("RGB", (200, 200), "white")
    image.paste((0, 0, 0), (50, 50, 150, 150))
    image.save(page_image)
    region = LayoutRegion("text", (20, 20, 180, 180), 1.0)

    with Image.open(page_image) as opened:
        crop = crop_region_for_ocr(
            opened,
            region,
            exclude_bboxes=((50, 50, 150, 150),),
        )

    assert crop.getpixel((40, 40)) == (255, 255, 255)
    assert crop.getpixel((70, 70)) == (255, 255, 255)


def test_xiaomi_ocr_preserves_region_order(tmp_path: Path):
    model_dir = tmp_path / "xiaomi-model"
    model_dir.mkdir()
    page_path = tmp_path / "page.png"
    Image.new("RGB", (300, 100), "white").save(page_path)
    regions = [
        LayoutRegion("text", (0, 0, 100, 100), 1.0),
        LayoutRegion("text", (100, 0, 200, 100), 1.0),
        LayoutRegion("text", (200, 0, 300, 100), 1.0),
    ]

    class OrderedOcr(XiaomiOcrEngine):
        def __init__(self):
            super().__init__(model_dir, batch_size=3)

        def _generate_batch(self, crop_paths, _prompt):
            assert len(crop_paths) == 3
            return ["one", "two", "three"]

    assert OrderedOcr().recognize_many(page_path, regions) == [
        "one",
        "two",
        "three",
    ]


def test_xiaomi_ocr_uses_documented_text_prompt(tmp_path: Path):
    model_dir = tmp_path / "prompt-model"
    model_dir.mkdir()
    page_path = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)
    prompts: list[str] = []

    class PromptOcr(XiaomiOcrEngine):
        def _generate_batch(self, _crop_paths, prompt):
            prompts.append(prompt)
            return ["Extracted title"]

    ocr = PromptOcr(model_dir, batch_size=1)

    assert ocr.recognize_many(
        page_path,
        [LayoutRegion("title", (0, 0, 100, 100), 1.0)],
    ) == ["Extracted title"]
    assert prompts == ["Extract the text in the image."]


def test_xiaomi_ocr_falls_back_to_single_region_after_batch_error(
    tmp_path: Path,
):
    model_dir = tmp_path / "fallback-model"
    model_dir.mkdir()
    page_path = tmp_path / "page.png"
    Image.new("RGB", (200, 100), "white").save(page_path)
    regions = [
        LayoutRegion("text", (0, 0, 100, 100), 1.0),
        LayoutRegion("text", (100, 0, 200, 100), 1.0),
    ]

    class FallbackOcr(XiaomiOcrEngine):
        def __init__(self):
            super().__init__(model_dir, batch_size=2)
            self.batch_sizes: list[int] = []
            self.next_result = 1

        def _generate_batch(self, crop_paths, _prompt):
            self.batch_sizes.append(len(crop_paths))
            if len(crop_paths) > 1:
                raise RuntimeError("batch too large")
            result = f"region-{self.next_result}"
            self.next_result += 1
            return [result]

    ocr = FallbackOcr()

    assert ocr.recognize_many(page_path, regions) == ["region-1", "region-2"]
    assert ocr.batch_sizes == [2, 1, 1]


def test_xiaomi_ocr_batches_across_pages_by_prompt(tmp_path: Path):
    model_dir = tmp_path / "cross-page-model"
    model_dir.mkdir()
    first_page = tmp_path / "cross-one.png"
    second_page = tmp_path / "cross-two.png"
    Image.new("RGB", (200, 100), "white").save(first_page)
    Image.new("RGB", (200, 100), "white").save(second_page)
    tasks = [
        OcrTask(first_page, LayoutRegion("text", (0, 0, 100, 50), 1.0)),
        OcrTask(first_page, LayoutRegion("formula", (0, 50, 100, 100), 1.0)),
        OcrTask(second_page, LayoutRegion("text", (0, 0, 100, 50), 1.0)),
    ]

    class CrossPageOcr(XiaomiOcrEngine):
        def __init__(self):
            super().__init__(model_dir, batch_size=8)
            self.calls: list[tuple[str, int]] = []

        def _generate_batch(self, crops, prompt):
            self.calls.append((prompt, len(crops)))
            return [f"call{len(self.calls)}-{index}" for index in range(len(crops))]

    ocr = CrossPageOcr()

    results = ocr.recognize_tasks(tasks)

    # 两页的正文合成一批（不是按页拆开），公式单独一批
    assert ocr.calls == [
        ("Extract the text in the image.", 2),
        (
            "Extract the mathematical formula as LaTeX only. "
            "Do not explain it and do not add Markdown code fences.",
            1,
        ),
    ]
    assert results == ["call1-0", "$$call2-0$$", "call1-1"]


def test_xiaomi_ocr_reports_each_region_as_soon_as_it_is_ready(tmp_path: Path):
    model_dir = tmp_path / "progress-model"
    model_dir.mkdir()
    page_path = tmp_path / "progress.png"
    Image.new("RGB", (200, 100), "white").save(page_path)
    tasks = [
        OcrTask(page_path, LayoutRegion("text", (0, 0, 100, 50), 1.0)),
        OcrTask(page_path, LayoutRegion("text", (0, 50, 100, 100), 1.0)),
    ]

    class StreamOcr(XiaomiOcrEngine):
        def __init__(self):
            super().__init__(model_dir, batch_size=2)

        def _generate_batch(self, crops, _prompt):
            return [f"text-{index}" for index in range(len(crops))]

    results: list[tuple[int, str]] = []
    progress: list[tuple[int, int]] = []

    StreamOcr().recognize_tasks(
        tasks,
        on_progress=lambda done, total: progress.append((done, total)),
        on_result=lambda index, text: results.append((index, text)),
    )

    assert results == [(0, "text-0"), (1, "text-1")]
    assert progress == [(2, 2)]


def test_xiaomi_ocr_builds_one_conversation_per_crop(tmp_path: Path):
    model_dir = tmp_path / "message-model"
    model_dir.mkdir()
    engine = XiaomiOcrEngine(model_dir)
    crop_paths = [tmp_path / "one.png", tmp_path / "two.png"]

    messages = engine._build_messages(crop_paths, "Extract the text in the image.")

    assert len(messages) == 2
    assert all(len(conversation) == 1 for conversation in messages)
    assert all(conversation[0]["role"] == "user" for conversation in messages)


def test_xiaomi_ocr_falls_back_when_batch_result_count_mismatches(
    tmp_path: Path,
):
    model_dir = tmp_path / "cardinality-model"
    model_dir.mkdir()
    page_path = tmp_path / "page.png"
    Image.new("RGB", (200, 100), "white").save(page_path)
    regions = [
        LayoutRegion("text", (0, 0, 100, 100), 1.0),
        LayoutRegion("text", (100, 0, 200, 100), 1.0),
    ]

    class MismatchedOcr(XiaomiOcrEngine):
        def __init__(self):
            super().__init__(model_dir, batch_size=2)
            self.batch_sizes: list[int] = []
            self.next_result = 1

        def _generate_batch(self, crop_paths, _prompt):
            self.batch_sizes.append(len(crop_paths))
            if len(crop_paths) > 1:
                return ["only-one-result"]
            result = f"region-{self.next_result}"
            self.next_result += 1
            return [result]

    ocr = MismatchedOcr()

    assert ocr.recognize_many(page_path, regions) == ["region-1", "region-2"]
    assert ocr.batch_sizes == [2, 1, 1]


def test_native_layout_extracts_embedded_text_without_yolo(tmp_path: Path):
    pdf_path = tmp_path / "native.pdf"
    _make_pdf(pdf_path)
    pages = PdfRenderer(dpi=120).render(pdf_path, tmp_path / "native-rendered")

    detected = NativeLayoutExtractor().detect_pdf(pdf_path, pages)

    regions = detected[1]
    assert any(region.text and "Fixture paper" in region.text for region in regions)
    assert all(region.bbox[2] > region.bbox[0] for region in regions)


def test_native_layout_preserves_drawn_tables_as_images(tmp_path: Path):
    pdf_path = tmp_path / "table.pdf"
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    page.draw_rect(pymupdf.Rect(40, 50, 340, 150), color=(0, 0, 0), width=1)
    page.draw_line((40, 100), (340, 100), color=(0, 0, 0), width=1)
    page.insert_text((50, 80), "Method", fontsize=11)
    page.insert_text((210, 80), "Result", fontsize=11)
    page.insert_text((50, 130), "Vision", fontsize=11)
    page.insert_text((210, 130), "Preserved", fontsize=11)
    document.save(pdf_path)
    document.close()
    pages = PdfRenderer(dpi=120).render(pdf_path, tmp_path / "table-rendered")

    regions = NativeLayoutExtractor().detect_pdf(pdf_path, pages)[1]

    assert any(region.kind == "table" for region in regions)
    assert all("Method" not in (region.text or "") for region in regions)


def test_native_layout_groups_horizontal_rules_into_full_table(tmp_path: Path):
    pdf_path = tmp_path / "rules-table.pdf"
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    for y in (50, 100, 150, 200):
        page.draw_line((40, y), (340, y), color=(0, 0, 0), width=1)
    page.insert_text((50, 75), "Header", fontsize=11)
    page.insert_text((50, 125), "PDP", fontsize=11)
    page.insert_text((50, 175), "spBLEU", fontsize=11)
    document.save(pdf_path)
    document.close()
    pages = PdfRenderer(dpi=120).render(pdf_path, tmp_path / "rules-rendered")

    regions = NativeLayoutExtractor().detect_pdf(pdf_path, pages)[1]
    tables = [region for region in regions if region.kind == "table"]

    assert len(tables) == 1
    x1, y1, x2, y2 = tables[0].bbox
    assert x2 - x1 > 450
    assert y2 - y1 > 230
    assert all(
        token not in (region.text or "")
        for region in regions
        for token in ("Header", "PDP", "spBLEU")
    )


def test_native_layout_removes_page_numbers(tmp_path: Path):
    pdf_path = tmp_path / "page-number.pdf"
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 200), "Body paragraph", fontsize=11)
    page.insert_text((300, 770), "12", fontsize=10)
    document.save(pdf_path)
    document.close()
    pages = PdfRenderer(dpi=120).render(pdf_path, tmp_path / "number-rendered")

    regions = NativeLayoutExtractor().detect_pdf(pdf_path, pages)[1]

    texts = [region.text for region in regions if region.text]
    assert "Body paragraph" in texts
    assert "12" not in texts


def test_native_layout_keeps_only_the_complete_top_image_of_a_figure(tmp_path: Path):
    full = tmp_path / "full.png"
    piece = tmp_path / "piece.png"
    tiny = tmp_path / "tiny.png"
    Image.new("RGB", (320, 220), "white").save(full)
    Image.new("RGB", (140, 140), "steelblue").save(piece)
    Image.new("RGB", (30, 20), "black").save(tiny)

    pdf_path = tmp_path / "figure.pdf"
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    page.insert_image(pymupdf.Rect(40, 40, 360, 260), filename=str(full))
    page.insert_image(pymupdf.Rect(60, 80, 200, 220), filename=str(piece))
    page.insert_image(pymupdf.Rect(220, 80, 340, 220), filename=str(piece))
    page.insert_image(pymupdf.Rect(10, 10, 40, 30), filename=str(tiny))
    page.insert_text((40, 285), "Figure caption", fontsize=9)
    document.save(pdf_path)
    document.close()
    pages = PdfRenderer(dpi=120).render(pdf_path, tmp_path / "figure-rendered")

    regions = NativeLayoutExtractor().detect_pdf(pdf_path, pages)[1]
    figures = [region for region in regions if region.kind == "figure"]

    assert len(figures) == 1
    x1, y1, x2, y2 = figures[0].bbox
    assert x2 - x1 > 500
    assert y2 - y1 > 350


def test_yolo_layout_worker_receives_configured_device(monkeypatch, tmp_path: Path):
    model_path = tmp_path / "layout.pt"
    model_path.write_bytes(b"model")
    image_path = tmp_path / "page.png"
    image_path.write_bytes(b"image")
    captured: dict = {}

    class Completed:
        returncode = 0
        stdout = 'PAPERTRANS_LAYOUT_JSON:{"1":[]}'
        stderr = ""

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs["env"]
        return Completed()

    monkeypatch.setattr("app.pipeline.layout.subprocess.run", fake_run)
    detector = DocLayoutDetector(model_path, device="cpu")
    detector.detect_many(
        [RenderedPage(page_number=1, image_path=image_path, width=100, height=100, text="")]
    )

    assert captured["command"][captured["command"].index("--device") + 1] == "cpu"
    assert captured["env"]["CUDA_VISIBLE_DEVICES"] == "-1"
