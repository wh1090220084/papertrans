import hashlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.pipeline.models import LayoutRegion


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_cache_key(*parts: str) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def write_json_atomic(path: Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_text_atomic(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json_cache(path: Path) -> dict | None:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def save_layout_cache(
    path: Path,
    cache_key: str,
    detected: dict[int, list[LayoutRegion]],
) -> None:
    write_json_atomic(
        path,
        {
            "cache_key": cache_key,
            "pages": {
                str(page_number): [_region_to_dict(region) for region in regions]
                for page_number, regions in detected.items()
            },
        },
    )


def load_layout_cache(
    path: Path,
    cache_key: str,
    expected_page_numbers: list[int] | None = None,
) -> dict[int, list[LayoutRegion]] | None:
    payload = read_json_cache(path)
    if payload is None or payload.get("cache_key") != cache_key:
        return None
    pages = payload.get("pages")
    if not isinstance(pages, dict):
        return None
    try:
        loaded: dict[int, list[LayoutRegion]] = {}
        for page_number, regions in pages.items():
            if not isinstance(regions, list):
                return None
            loaded[int(page_number)] = [
                _region_from_dict(region) for region in regions
            ]
        if (
            expected_page_numbers is not None
            and set(loaded) != set(expected_page_numbers)
        ):
            return None
        return loaded
    except (TypeError, ValueError, KeyError):
        return None


def save_ocr_cache(
    path: Path,
    cache_key: str,
    page_number: int,
    region_count: int,
    texts: list[str],
) -> None:
    write_json_atomic(
        path,
        {
            "cache_key": cache_key,
            "page_number": page_number,
            "region_count": region_count,
            "texts": texts,
        },
    )


def load_ocr_cache(
    path: Path,
    cache_key: str,
    page_number: int,
    region_count: int,
) -> list[str] | None:
    payload = read_json_cache(path)
    if payload is None:
        return None
    if (
        payload.get("cache_key") != cache_key
        or payload.get("page_number") != page_number
        or payload.get("region_count") != region_count
    ):
        return None
    texts = payload.get("texts")
    if not isinstance(texts, list) or len(texts) != region_count:
        return None
    if not all(isinstance(text, str) for text in texts):
        return None
    return texts


def _region_to_dict(region: LayoutRegion) -> dict[str, Any]:
    return {
        "kind": region.kind,
        "bbox": list(region.bbox),
        "confidence": region.confidence,
        "text": region.text,
        "crop_bbox": list(region.crop_bbox) if region.crop_bbox is not None else None,
        "crop_mask_bboxes": [list(box) for box in region.crop_mask_bboxes],
    }


def _region_from_dict(payload: dict[str, Any]) -> LayoutRegion:
    crop_bbox = payload.get("crop_bbox")
    return LayoutRegion(
        kind=payload["kind"],
        bbox=_bbox(payload["bbox"]),
        confidence=float(payload["confidence"]),
        text=payload.get("text"),
        crop_bbox=_bbox(crop_bbox) if crop_bbox is not None else None,
        crop_mask_bboxes=tuple(
            _bbox(box) for box in payload.get("crop_mask_bboxes", [])
        ),
    )


def _bbox(value: Any) -> tuple[float, float, float, float]:
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError("invalid bounding box")
    return tuple(float(coordinate) for coordinate in value)  # type: ignore[return-value]
