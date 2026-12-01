import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.pipeline.models import LayoutRegion, LocalModelError, RenderedPage

LABEL_MAP = {
    "title": "title",
    "section-header": "heading",
    "text": "text",
    "caption": "caption",
    "footnote": "reference",
    "formula": "formula",
    "picture": "figure",
    "figure": "figure",
    "table": "table",
    "list-table": "table",
}


def region_to_dict(
    kind: str,
    bbox: tuple[float, float, float, float],
    confidence: float,
) -> dict:
    return {"kind": kind, "bbox": list(bbox), "confidence": confidence}


def _intersection_ratio(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> float:
    x1 = max(first[0], second[0])
    y1 = max(first[1], second[1])
    x2 = min(first[2], second[2])
    y2 = min(first[3], second[3])
    if x2 <= x1 or y2 <= y1:
        return 0.0
    intersection = (x2 - x1) * (y2 - y1)
    area = max(1.0, (first[2] - first[0]) * (first[3] - first[1]))
    return intersection / area


def _box_area(box: tuple[float, float, float, float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _union_boxes(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def _is_page_number(text: str, box: tuple[float, float, float, float], page_height: float) -> bool:
    normalized = " ".join(text.split())
    if box[1] > page_height * 0.08 and box[3] < page_height * 0.92:
        return False
    if re.fullmatch(r"(?:page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?", normalized, flags=re.IGNORECASE):
        return True
    return bool(
        re.fullmatch(r"[ivxlcdm]{1,8}", normalized, flags=re.IGNORECASE)
        and len(normalized) <= 6
    )


def _consolidate_visual_boxes(
    table_boxes: list[tuple[float, float, float, float]],
    image_boxes: list[tuple[float, float, float, float]],
    page_area: float,
) -> list[tuple[str, tuple[float, float, float, float]]]:
    groups: list[dict] = []
    for kind, box in [
        *[("table", box) for box in table_boxes],
        *[("figure", box) for box in image_boxes],
    ]:
        matches = [
            group
            for group in groups
            if max(
                _intersection_ratio(box, group["bbox"]),
                _intersection_ratio(group["bbox"], box),
            )
            >= 0.45
        ]
        if not matches:
            groups.append({"kinds": {kind}, "boxes": [box], "bbox": box})
            continue

        merged_boxes = [box, *[item for group in matches for item in group["boxes"]]]
        merged_kinds = {kind, *[item for group in matches for item in group["kinds"]]}
        for group in matches:
            groups.remove(group)
        groups.append(
            {
                "kinds": merged_kinds,
                "boxes": merged_boxes,
                "bbox": _union_boxes(merged_boxes),
            }
        )

    consolidated: list[tuple[str, tuple[float, float, float, float]]] = []
    seen: set[tuple[float, float, float, float]] = set()
    for group in groups:
        box = tuple(round(value, 2) for value in group["bbox"])
        if box in seen:
            continue
        seen.add(box)
        kind = "table" if "table" in group["kinds"] else "figure"
        if kind == "figure" and _box_area(box) < page_area * 0.01:
            continue
        consolidated.append((kind, box))
    return consolidated


def _horizontal_rule_table_boxes(
    drawings: list[dict],
    text_blocks: list,
) -> list[tuple[float, float, float, float]]:
    lines = [
        tuple(float(value) for value in drawing["rect"])
        for drawing in drawings
        if drawing.get("rect") is not None
        and float(drawing["rect"].width) >= 100
        and float(drawing["rect"].height) <= 3
    ]
    lines.sort(key=lambda box: box[1])
    groups: list[list[tuple[float, float, float, float]]] = []
    for line in lines:
        matching_group = None
        for group in groups:
            group_box = _union_boxes(group)
            overlap = max(0.0, min(line[2], group_box[2]) - max(line[0], group_box[0]))
            minimum_width = max(1.0, min(line[2] - line[0], group_box[2] - group_box[0]))
            vertical_gap = line[1] - group_box[3]
            if overlap / minimum_width >= 0.6 and vertical_gap <= 160:
                matching_group = group
                break
        if matching_group is None:
            groups.append([line])
        else:
            matching_group.append(line)

    boxes: list[tuple[float, float, float, float]] = []
    for group in groups:
        if len(group) < 2:
            continue
        box = _union_boxes(group)
        contained_rows = sum(
            1
            for block in text_blocks
            if box[1] <= (float(block[1]) + float(block[3])) / 2 <= box[3]
            and min(float(block[2]), box[2]) - max(float(block[0]), box[0]) > 0
        )
        if contained_rows >= 2:
            boxes.append(box)
    return boxes


class NativeLayoutExtractor:
    cache_version = "native-layout-v1"

    def detect_pdf(
        self,
        pdf_path: Path,
        pages: list[RenderedPage],
    ) -> dict[int, list[LayoutRegion]]:
        import pymupdf

        detected: dict[int, list[LayoutRegion]] = {}
        with pymupdf.open(pdf_path) as document:
            for rendered in pages:
                pdf_page = document[rendered.page_number - 1]
                scale_x = rendered.width / pdf_page.rect.width
                scale_y = rendered.height / pdf_page.rect.height

                def scale_bbox(rect) -> tuple[float, float, float, float]:
                    return (
                        float(rect[0]) * scale_x,
                        float(rect[1]) * scale_y,
                        float(rect[2]) * scale_x,
                        float(rect[3]) * scale_y,
                    )

                text_blocks = [
                    block
                    for block in pdf_page.get_text("blocks", sort=True)
                    if len(block) >= 7 and int(block[6]) == 0 and str(block[4]).strip()
                ]

                table_boxes: list[tuple[float, float, float, float]] = []
                try:
                    tables = pdf_page.find_tables().tables
                except Exception:
                    tables = []
                for table in tables:
                    table_boxes.append(tuple(float(value) for value in table.bbox))

                drawings = pdf_page.get_drawings()
                for drawing in drawings:
                    rect = drawing.get("rect")
                    if rect is None or rect.width < 100 or rect.height < 30:
                        continue
                    candidate = tuple(float(value) for value in rect)
                    contained_blocks = sum(
                        1
                        for block in text_blocks
                        if _intersection_ratio(
                            tuple(float(value) for value in block[:4]),
                            candidate,
                        )
                        > 0.6
                    )
                    if contained_blocks >= 2:
                        table_boxes.append(candidate)
                table_boxes.extend(_horizontal_rule_table_boxes(drawings, text_blocks))

                image_boxes: list[tuple[float, float, float, float]] = []
                for image in pdf_page.get_images(full=True):
                    try:
                        rects = pdf_page.get_image_rects(image[0])
                    except Exception:
                        rects = []
                    image_boxes.extend(
                        tuple(float(value) for value in rect)
                        for rect in rects
                        if rect.width > 2 and rect.height > 2
                    )
                image_boxes = list(dict.fromkeys(image_boxes))

                regions: list[LayoutRegion] = []
                visual_boxes = _consolidate_visual_boxes(
                    table_boxes,
                    image_boxes,
                    pdf_page.rect.width * pdf_page.rect.height,
                )
                for kind, box in visual_boxes:
                    regions.append(
                        LayoutRegion(
                            kind=kind,
                            bbox=scale_bbox(box),
                            confidence=1.0,
                        )
                    )

                obscured_boxes = [box for _kind, box in visual_boxes]
                for index, block in enumerate(text_blocks):
                    box = tuple(float(value) for value in block[:4])
                    text = str(block[4]).strip()
                    if _is_page_number(text, box, pdf_page.rect.height):
                        continue
                    if any(_intersection_ratio(box, obscured) > 0.25 for obscured in obscured_boxes):
                        continue
                    kind = (
                        "title"
                        if rendered.page_number == 1
                        and index == 0
                        and box[1] < pdf_page.rect.height * 0.3
                        else "text"
                    )
                    regions.append(
                        LayoutRegion(
                            kind=kind,
                            bbox=scale_bbox(box),
                            confidence=1.0,
                            text=text,
                        )
                    )

                if not text_blocks and not rendered.text:
                    regions = [
                        LayoutRegion(
                            kind="text",
                            bbox=(0, 0, rendered.width, rendered.height),
                            confidence=1.0,
                        )
                    ]
                detected[rendered.page_number] = sorted(
                    regions,
                    key=lambda region: (region.bbox[1], region.bbox[0]),
                )
        return detected


class DocLayoutDetector:
    cache_version = "doclayout-yolo-v1"

    def __init__(
        self,
        model_path: Path,
        *,
        confidence: float = 0.2,
        device: str | None = "cpu",
    ) -> None:
        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise LocalModelError(f"DocLayout-YOLO model not found: {self.model_path}")
        self.confidence = confidence
        self.device = device
        self._model: Any | None = None

    def _load(self) -> Any:
        if self._model is None:
            from doclayout_yolo import YOLOv10

            self._model = YOLOv10(str(self.model_path))
        return self._model

    def detect(self, page: RenderedPage) -> list[LayoutRegion]:
        return self.detect_many([page])[page.page_number]

    def detect_many(self, pages: list[RenderedPage]) -> dict[int, list[LayoutRegion]]:
        payload = [
            {
                "page_number": page.page_number,
                "image_path": str(page.image_path.resolve()),
            }
            for page in pages
        ]
        env = os.environ.copy()
        if self.device == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = "-1"
        env["PYTHONIOENCODING"] = "utf-8"
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.pipeline.layout_worker",
                "--model",
                str(self.model_path),
                "--confidence",
                str(self.confidence),
                "--device",
                str(self.device or "cpu"),
            ],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=600,
            check=False,
        )
        if process.returncode != 0:
            raise RuntimeError(
                f"Layout worker exited with code {process.returncode}: {process.stderr[-2000:]}"
            )
        sentinel = "PAPERTRANS_LAYOUT_JSON:"
        line = next(
            (item for item in reversed(process.stdout.splitlines()) if item.startswith(sentinel)),
            None,
        )
        if line is None:
            raise RuntimeError(f"Layout worker returned no result: {process.stdout[-2000:]}")
        raw = json.loads(line[len(sentinel) :])
        return {
            int(page_number): [
                LayoutRegion(
                    kind=item["kind"],
                    bbox=tuple(item["bbox"]),
                    confidence=item["confidence"],
                )
                for item in regions
            ]
            for page_number, regions in raw.items()
        }

    def unload(self) -> None:
        self._model = None
