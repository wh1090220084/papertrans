import json
import os
import subprocess
import sys
import types
from pathlib import Path

from app.pipeline.layout import (
    _box_area,
    _consolidate_visual_boxes,
    _intersection_ratio,
    _is_page_number,
)
from app.pipeline.models import LayoutRegion, RenderedPage

_LABEL_MAP = {
    "doc_title": "title",
    "title": "title",
    "paragraph_title": "heading",
    "section_header": "heading",
    "text": "text",
    "abstract": "text",
    "content": "text",
    "algorithm": "text",
    "reference_content": "text",
    "figure_title": "caption",
    "figure_table_chart_title": "caption",
    "image_caption": "caption",
    "table_caption": "caption",
    "table_title": "caption",
    # PP-DocLayoutV3/V4 label, a short note printed inside a chart or diagram
    "vision_footnote": "caption",
    "image": "figure",
    "figure": "figure",
    "chart": "figure",
    "table": "table",
    "formula": "formula",
    "display_formula": "formula",
    "interline_formula": "formula",
    "equation": "formula",
    "reference": "reference",
    "footnote": "reference",
    "vertical_text": "text",
}

_IGNORED_LABELS = {
    "number",
    "page_number",
    "header",
    "header_image",
    "footer",
    "footer_image",
    "aside_text",
    "seal",
    # The equation number printed at the right of a display formula. It is
    # folded into the formula box by ``_absorb_formula_numbers`` so OCR reads
    # the whole line exactly once.
    "formula_number",
    # PP-DocLayoutV3/V4 cut inline math (``$x_i$``) out of a paragraph into its
    # own box. The surrounding ``text`` box still covers that line, so keeping
    # it would OCR and translate the same formula twice — the exact bug the
    # markdown de-duplication heuristics had to mop up for plus-L output.
    "inline_formula",
}


def install_modelscope_stub() -> None:
    if "modelscope" in sys.modules:
        return
    module = types.ModuleType("modelscope")

    def unavailable_download(*_args, **_kwargs):
        raise RuntimeError(
            "Layout model is not cached locally and ModelScope download is "
            "disabled in the GPU worker"
        )

    module.snapshot_download = unavailable_download
    sys.modules["modelscope"] = module


def _content_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            if key in value:
                return _content_text(value[key])
    if isinstance(value, list):
        return "\n".join(_content_text(item) for item in value if _content_text(item))
    return str(value).strip()


def _merge_adjacent_figure_boxes(
    boxes: list[tuple[str, tuple[float, float, float, float]]],
    page_width: float,
) -> list[tuple[str, tuple[float, float, float, float]]]:
    merged: list[tuple[str, tuple[float, float, float, float]]] = []
    max_gap = max(1.0, page_width * 0.08)
    for kind, box in boxes:
        if kind != "figure":
            merged.append((kind, box))
            continue
        match_index = None
        for index, (other_kind, other_box) in enumerate(merged):
            if other_kind != "figure":
                continue
            overlap = max(0.0, min(box[3], other_box[3]) - max(box[1], other_box[1]))
            min_height = max(1.0, min(box[3] - box[1], other_box[3] - other_box[1]))
            horizontal_gap = max(box[0], other_box[0]) - min(box[2], other_box[2])
            if overlap / min_height >= 0.4 and horizontal_gap <= max_gap:
                match_index = index
                break
        if match_index is None:
            merged.append((kind, box))
            continue
        other_kind, other_box = merged[match_index]
        merged[match_index] = (
            other_kind,
            (
                min(box[0], other_box[0]),
                min(box[1], other_box[1]),
                max(box[2], other_box[2]),
                max(box[3], other_box[3]),
            ),
        )
    return merged


def _merge_vertically_adjacent_tables(
    boxes: list[tuple[str, tuple[float, float, float, float]]],
    page_height: float,
) -> list[tuple[str, tuple[float, float, float, float]]]:
    table_boxes = sorted(
        [box for kind, box in boxes if kind == "table"],
        key=lambda box: (box[1], box[0]),
    )
    other_boxes = [(kind, box) for kind, box in boxes if kind != "table"]
    merged_tables: list[tuple[float, float, float, float]] = []
    max_vertical_gap = max(1.0, page_height * 0.04)
    for box in table_boxes:
        if not merged_tables:
            merged_tables.append(box)
            continue
        previous = merged_tables[-1]
        horizontal_overlap = max(0.0, min(box[2], previous[2]) - max(box[0], previous[0]))
        min_width = max(1.0, min(box[2] - box[0], previous[2] - previous[0]))
        vertical_gap = box[1] - previous[3]
        if horizontal_overlap / min_width >= 0.8 and vertical_gap <= max_vertical_gap:
            merged_tables[-1] = (
                min(box[0], previous[0]),
                min(box[1], previous[1]),
                max(box[2], previous[2]),
                max(box[3], previous[3]),
            )
        else:
            merged_tables.append(box)
    return other_boxes + [("table", box) for box in merged_tables]


def _spans_columns(region: LayoutRegion, page_width: float) -> bool:
    x1, _y1, x2, _y2 = region.bbox
    return x1 <= page_width * 0.45 and x2 >= page_width * 0.55


def _order_column_group(
    regions: list[LayoutRegion],
    page_width: float,
) -> list[LayoutRegion]:
    left: list[LayoutRegion] = []
    right: list[LayoutRegion] = []
    for region in regions:
        center_x = (region.bbox[0] + region.bbox[2]) / 2
        (left if center_x <= page_width / 2 else right).append(region)
    sort_key = lambda region: (region.bbox[1], region.bbox[0])
    return sorted(left, key=sort_key) + sorted(right, key=sort_key)


def _order_regions_for_reading(
    regions: list[LayoutRegion],
    page_width: float,
) -> list[LayoutRegion]:
    spanning = sorted(
        [region for region in regions if _spans_columns(region, page_width)],
        key=lambda region: (region.bbox[1], region.bbox[0]),
    )
    column_regions = [
        region for region in regions if not _spans_columns(region, page_width)
    ]
    ordered: list[LayoutRegion] = []
    remaining = list(column_regions)
    for region in spanning:
        above = [
            candidate
            for candidate in remaining
            if candidate.bbox[3] <= region.bbox[1] + 2
        ]
        ordered.extend(_order_column_group(above, page_width))
        above_ids = {id(candidate) for candidate in above}
        remaining = [
            candidate for candidate in remaining if id(candidate) not in above_ids
        ]
        ordered.append(region)
    ordered.extend(_order_column_group(remaining, page_width))
    return ordered


def _visual_crop_bbox(
    visual_box: tuple[float, float, float, float],
    caption_box: tuple[float, float, float, float] | None,
    text_regions: list[tuple[int, LayoutRegion]],
    page_width: float,
    page_height: float,
) -> tuple[float, float, float, float]:
    padding_x = max(16.0, min(24.0, round(page_width * 0.015)))
    padding_y = max(16.0, min(24.0, round(page_height * 0.015)))
    content_box = (
        (
            min(visual_box[0], caption_box[0]),
            min(visual_box[1], caption_box[1]),
            max(visual_box[2], caption_box[2]),
            max(visual_box[3], caption_box[3]),
        )
        if caption_box is not None
        else visual_box
    )
    crop = (
        max(0.0, content_box[0] - padding_x),
        max(0.0, content_box[1] - padding_y),
        min(page_width, content_box[2] + padding_x),
        min(page_height, content_box[3] + padding_y),
    )
    content_height = max(1.0, content_box[3] - content_box[1])
    for _order, region in text_regions:
        if caption_box is not None and region.bbox == caption_box:
            continue
        horizontal_overlap = max(
            0.0,
            min(region.bbox[2], content_box[2]) - max(region.bbox[0], content_box[0]),
        )
        min_width = max(
            1.0,
            min(region.bbox[2] - region.bbox[0], content_box[2] - content_box[0]),
        )
        if horizontal_overlap / min_width < 0.4:
            continue
        ends_near_top = (
            crop[1]
            <= region.bbox[3]
            <= content_box[1] + content_height * 0.35
        )
        starts_above = region.bbox[1] <= content_box[1] + padding_y
        if ends_near_top and starts_above:
            crop = (crop[0], max(crop[1], region.bbox[3]), crop[2], crop[3])
        starts_near_bottom = (
            content_box[1] + content_height * 0.65
            <= region.bbox[1]
            <= crop[3]
        )
        extends_below = region.bbox[3] >= content_box[3] - padding_y
        if starts_near_bottom and extends_below:
            crop = (crop[0], crop[1], crop[2], min(crop[3], region.bbox[1]))
    return crop


def _is_inline_formula_of_caption(
    formula: LayoutRegion,
    captions: list[LayoutRegion],
) -> bool:
    """Tell whether PP-Structure cut a formula out of a caption's text line.

    The detector sometimes segments the inline math inside a caption into its
    own ``formula`` block. Captions are exported as part of the visual crop, so
    such a formula is already visible inside the image: translating it again
    would duplicate it as a display equation, and masking it out of the crop
    would punch a white hole into the caption.
    """
    formula_area = _box_area(formula.bbox)
    if formula_area <= 0:
        return False
    for caption in captions:
        caption_area = _box_area(caption.bbox)
        if caption_area <= 0 or formula_area > caption_area * 0.5:
            continue
        if _intersection_ratio(formula.bbox, caption.bbox) >= 0.8:
            return True
    return False


def _caption_candidate_score(
    caption: LayoutRegion,
    visual_box: tuple[float, float, float, float],
    page_height: float,
) -> float | None:
    caption_width = max(1.0, caption.bbox[2] - caption.bbox[0])
    visual_width = max(1.0, visual_box[2] - visual_box[0])
    horizontal_overlap = max(
        0.0,
        min(caption.bbox[2], visual_box[2]) - max(caption.bbox[0], visual_box[0]),
    )
    if horizontal_overlap / min(caption_width, visual_width) < 0.5:
        return None
    vertical_gap = min(
        abs(caption.bbox[1] - visual_box[3]),
        abs(visual_box[1] - caption.bbox[3]),
    )
    if vertical_gap > max(24.0, page_height * 0.04):
        return None
    return vertical_gap


def _crop_mask_bboxes(
    crop_box: tuple[float, float, float, float],
    caption_box: tuple[float, float, float, float] | None,
    text_regions: list[tuple[int, LayoutRegion]],
) -> tuple[tuple[float, float, float, float], ...]:
    masks: list[tuple[float, float, float, float]] = []
    for _order, region in text_regions:
        if caption_box is not None and region.bbox == caption_box:
            continue
        intersection = max(
            0.0,
            min(crop_box[2], region.bbox[2]) - max(crop_box[0], region.bbox[0]),
        ) * max(
            0.0,
            min(crop_box[3], region.bbox[3]) - max(crop_box[1], region.bbox[1]),
        )
        region_area = (region.bbox[2] - region.bbox[0]) * (
            region.bbox[3] - region.bbox[1]
        )
        if intersection / max(1.0, region_area) >= 0.05:
            masks.append(region.bbox)
    return tuple(masks)


def _absorb_formula_numbers(blocks: list[dict], page_width: float) -> None:
    """Grow each display-formula box so it swallows its equation number.

    PP-DocLayoutV4 reports ``display_formula`` and the trailing ``(13)`` as two
    boxes. They sit on the same baseline, so cropping the formula alone would
    drop the number from the page. Widening the box to the right keeps the
    number in the same OCR crop, which is how plus-L behaved.
    """
    numbers = [
        block
        for block in blocks
        if str(block.get("block_label", "")).lower() == "formula_number"
    ]
    if not numbers:
        return
    # The number is right-aligned at the page (or column) margin, so the gap to
    # the equation can be wide; only blank space sits in between.
    max_gap = max(8.0, page_width * 0.45)
    for block in blocks:
        if str(block.get("block_label", "")).lower() not in {
            "formula",
            "display_formula",
            "interline_formula",
            "equation",
        }:
            continue
        bbox = [float(value) for value in block.get("block_bbox", [0, 0, 0, 0])]
        for number in numbers:
            number_bbox = [float(value) for value in number.get("block_bbox", [])]
            if len(number_bbox) != 4:
                continue
            center_y = (number_bbox[1] + number_bbox[3]) / 2
            if not bbox[1] - 2 <= center_y <= bbox[3] + 2:
                continue
            gap = number_bbox[0] - bbox[2]
            if gap < -2 or gap > max_gap:
                continue
            bbox[2] = max(bbox[2], number_bbox[2])
            bbox[1] = min(bbox[1], number_bbox[1])
            bbox[3] = max(bbox[3], number_bbox[3])
        block["block_bbox"] = bbox


def _visual_slot(
    region: LayoutRegion,
    ordered_text: list[tuple[int, LayoutRegion]],
) -> float:
    """Where a box without a predicted order falls in the ordered text flow."""
    center = (region.bbox[1] + region.bbox[3]) / 2
    position = 0
    for index, (_order, text_region) in enumerate(ordered_text):
        text_center = (text_region.bbox[1] + text_region.bbox[3]) / 2
        if text_center <= center:
            position = index + 1
    return position - 0.5


def parse_pp_structure_page(page: dict) -> list[LayoutRegion]:
    width = float(page.get("width") or 0)
    height = float(page.get("height") or 0)
    blocks = page.get("parsing_res_list") or []
    # PP-DocLayoutV3/V4 predict reading order; plus-L does not. Only trust the
    # predicted order when at least one block carries it.
    has_model_order = any(
        raw.get("block_order") is not None for raw in blocks
    )
    _absorb_formula_numbers(blocks, width)

    visual_blocks: list[dict] = []
    text_regions: list[tuple[int, LayoutRegion]] = []
    for index, raw in enumerate(blocks):
        label = str(raw.get("block_label", "")).lower()
        if label in _IGNORED_LABELS:
            continue
        kind = _LABEL_MAP.get(label)
        if kind is None:
            continue
        bbox = tuple(float(value) for value in raw.get("block_bbox", [0, 0, 0, 0]))
        text = _content_text(raw.get("block_content"))
        # V4 orders text-like blocks only (table/figure get ``None``), so keep
        # the raw value and resolve the rest geometrically further down.
        order = (
            None
            if raw.get("block_order") is None
            else int(raw["block_order"])
        )
        if kind in {"figure", "table"}:
            visual_blocks.append({"kind": kind, "bbox": bbox})
            continue
        if _is_page_number(text, bbox, height):
            continue
        if kind == "formula" and text and not text.lstrip().startswith("$"):
            text = f"$${text}$$"
        text_regions.append(
            (
                order,
                LayoutRegion(kind=kind, bbox=bbox, confidence=1.0, text=text or None),
            )
        )

    caption_regions = [
        region for _order, region in text_regions if region.kind == "caption"
    ]
    if caption_regions:
        text_regions = [
            (order, region)
            for order, region in text_regions
            if not (
                region.kind == "formula"
                and _is_inline_formula_of_caption(region, caption_regions)
            )
        ]

    table_boxes = [
        block["bbox"] for block in visual_blocks if block["kind"] == "table"
    ]
    image_boxes = [
        block["bbox"] for block in visual_blocks if block["kind"] == "figure"
    ]
    consolidated_boxes = _consolidate_visual_boxes(
        table_boxes,
        image_boxes,
        width * height,
    )
    consolidated_boxes = _merge_adjacent_figure_boxes(consolidated_boxes, width)
    consolidated_boxes = _merge_vertically_adjacent_tables(consolidated_boxes, height)
    captions = [
        (order, region)
        for order, region in text_regions
        if region.kind == "caption"
    ]
    assigned_captions: dict[
        tuple[str, tuple[float, float, float, float]],
        tuple[int, LayoutRegion],
    ] = {}
    assigned_caption_ids: set[int] = set()
    for kind, bbox in sorted(
        consolidated_boxes,
        key=lambda item: (item[1][1], item[1][0]),
    ):
        candidates = [
            (score, order, caption)
            for order, caption in captions
            if (
                score := _caption_candidate_score(caption, bbox, height)
            )
            is not None
            and id(caption) not in assigned_caption_ids
        ]
        if not candidates:
            continue
        directional_candidates = [
            item
            for item in candidates
            if (
                kind == "table"
                and item[2].bbox[3] <= bbox[1]
                or kind == "figure"
                and item[2].bbox[1] >= bbox[3]
            )
        ]
        if directional_candidates:
            candidates = directional_candidates
        _score, order, caption = min(candidates, key=lambda item: item[0])
        assigned_captions[(kind, bbox)] = (order, caption)
        assigned_caption_ids.add(id(caption))

    crop_boxes: list[tuple[float, float, float, float]] = []
    for kind, bbox in consolidated_boxes:
        caption_item = assigned_captions.get((kind, bbox))
        caption_box = caption_item[1].bbox if caption_item is not None else None
        crop_boxes.append(
            _visual_crop_bbox(
                bbox,
                caption_box,
                text_regions,
                width,
                height,
            )
        )

    visual_boxes = [bbox for _kind, bbox in consolidated_boxes]
    filtered_text = [
        (order, region)
        for order, region in text_regions
        if id(region) not in assigned_caption_ids
        and not any(_intersection_ratio(region.bbox, box) > 0.25 for box in visual_boxes)
    ]

    visual_regions: list[LayoutRegion] = []
    for (kind, bbox), crop_bbox in zip(consolidated_boxes, crop_boxes, strict=True):
        visual_regions.append(
            LayoutRegion(
                kind=kind,
                bbox=bbox,
                confidence=1.0,
                crop_bbox=crop_bbox,
                # Only text that survives next to the image may be blanked out.
                # Anything swallowed by the visual box is dropped from the text
                # and has to stay readable inside the crop.
                crop_mask_bboxes=_crop_mask_bboxes(crop_bbox, None, filtered_text),
            )
        )

    if has_model_order:
        # V4 solves reflow for text, but leaves ``order`` empty on tables,
        # figures and captions. Slot those between the ordered text blocks by
        # vertical position: if ``pos`` text blocks sit above the box, it sorts
        # a half step before text ``pos``.
        ordered_text = sorted(
            [(order, region) for order, region in filtered_text if order is not None],
            key=lambda item: item[0],
        )
        keyed: list[tuple[tuple[float, float], LayoutRegion]] = [
            ((float(index), 0.0), region)
            for index, (_order, region) in enumerate(ordered_text)
        ]
        for region in visual_regions:
            keyed.append(
                (
                    (
                        _visual_slot(region, ordered_text),
                        (region.bbox[1] + region.bbox[3]) / 2,
                    ),
                    region,
                )
            )
        for order, region in filtered_text:
            if order is not None:
                continue
            keyed.append(
                (
                    (
                        _visual_slot(region, ordered_text),
                        (region.bbox[1] + region.bbox[3]) / 2,
                    ),
                    region,
                )
            )
        return [
            region
            for _key, region in sorted(keyed, key=lambda item: item[0])
        ]

    ordered_region_values = _order_regions_for_reading(
        [region for _order, region in filtered_text] + visual_regions,
        width,
    )
    ordered_regions = [
        [order, region]
        for order, region in enumerate(ordered_region_values)
    ]
    for visual_item in ordered_regions:
        visual_order, visual_region = visual_item
        if visual_region.kind not in {"figure", "table"}:
            continue
        side_notes = [
            item
            for item in ordered_regions
            if item[1].kind in {"text", "reference", "caption"}
            and item[1].bbox[0] >= visual_region.bbox[2] - 2
            and item[1].bbox[0] - visual_region.bbox[2] <= width * 0.15
            and (
                max(
                    0.0,
                    min(item[1].bbox[3], visual_region.bbox[3])
                    - max(item[1].bbox[1], visual_region.bbox[1]),
                )
                / max(
                    1.0,
                    min(
                        item[1].bbox[3] - item[1].bbox[1],
                        visual_region.bbox[3] - visual_region.bbox[1],
                    ),
                )
                >= 0.5
            )
        ]
        if side_notes:
            start_order = min(visual_order, *(item[0] for item in side_notes))
            visual_item[0] = start_order
            ordered_notes = sorted(side_notes, key=lambda value: value[0])
            for offset, item in enumerate(ordered_notes, start=1):
                item[0] = start_order + offset

    return [
        region
        for _order, region in sorted(ordered_regions, key=lambda item: item[0])
    ]


class PPStructureV3Analyzer:
    cache_version = "pp-doclayout-v4"

    def __init__(self, *, device: str = "cpu") -> None:
        self.device = device

    def detect_pdf(
        self,
        _pdf_path: Path,
        pages: list[RenderedPage],
    ) -> dict[int, list[LayoutRegion]]:
        payload = [
            {
                "page_number": page.page_number,
                "image_path": str(page.image_path.resolve()),
            }
            for page in pages
        ]
        env = os.environ.copy()
        env["PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT"] = "False"
        env["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
        env["PADDLE_PDX_MODEL_SOURCE"] = "modelscope"
        env["PYTHONIOENCODING"] = "utf-8"
        if self.device == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = "-1"
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.pipeline.pp_structure_worker",
                "--device",
                self.device,
            ],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=7200,
            check=False,
        )
        if process.returncode != 0:
            raise RuntimeError(
                f"PP-StructureV3 worker exited with code {process.returncode}: "
                f"{process.stderr[-3000:]}"
            )
        sentinel = "PAPERTRANS_PP_STRUCTURE_JSON:"
        line = next(
            (
                item
                for item in reversed(process.stdout.splitlines())
                if item.startswith(sentinel)
            ),
            None,
        )
        if line is None:
            raise RuntimeError(
                f"PP-StructureV3 worker returned no result: {process.stdout[-3000:]}"
            )
        raw = json.loads(line[len(sentinel) :])
        return {
            int(page_number): parse_pp_structure_page(page)
            for page_number, page in raw.items()
        }
