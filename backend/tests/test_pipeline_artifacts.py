import json
from pathlib import Path

from app.pipeline.artifacts import (
    build_cache_key,
    file_sha256,
    load_layout_cache,
    load_ocr_cache,
    read_json_cache,
    save_layout_cache,
    save_ocr_cache,
    write_json_atomic,
)
from app.pipeline.models import LayoutRegion


def test_layout_cache_round_trips_all_region_geometry(tmp_path: Path):
    path = tmp_path / "layout.json"
    detected = {
        1: [
            LayoutRegion(
                "table",
                (10.0, 20.0, 300.0, 400.0),
                0.97,
                text="Table notes",
                crop_bbox=(8.0, 18.0, 302.0, 402.0),
                crop_mask_bboxes=((200.0, 200.0, 250.0, 260.0),),
            )
        ]
    }

    save_layout_cache(path, "layout-key", detected)

    assert load_layout_cache(path, "layout-key") == detected
    assert load_layout_cache(path, "different-key") is None


def test_ocr_cache_rejects_wrong_region_count(tmp_path: Path):
    path = tmp_path / "page-0001.json"
    save_ocr_cache(path, "ocr-key", 1, 2, ["first", "second"])

    assert load_ocr_cache(path, "ocr-key", 1, 2) == ["first", "second"]
    assert load_ocr_cache(path, "ocr-key", 1, 3) is None


def test_corrupt_cache_is_treated_as_missing(tmp_path: Path):
    path = tmp_path / "layout.json"
    path.write_text("{not-json", encoding="utf-8")

    assert load_layout_cache(path, "layout-key") is None


def test_layout_cache_rejects_incomplete_or_corrupt_expected_pages(tmp_path: Path):
    path = tmp_path / "layout.json"
    save_layout_cache(
        path,
        "layout-key",
        {1: [LayoutRegion("text", (0, 0, 100, 100), 1.0)]},
    )

    assert load_layout_cache(
        path,
        "layout-key",
        expected_page_numbers=[1, 2],
    ) is None

    payload = read_json_cache(path)
    assert payload is not None
    payload["pages"]["1"] = "corrupt"
    write_json_atomic(path, payload)

    assert load_layout_cache(
        path,
        "layout-key",
        expected_page_numbers=[1],
    ) is None


def test_read_json_cache_returns_none_for_non_object(tmp_path: Path):
    path = tmp_path / "data.json"
    path.write_text("[]", encoding="utf-8")

    assert read_json_cache(path) is None


def test_atomic_write_leaves_no_temporary_file(tmp_path: Path):
    path = tmp_path / "nested" / "data.json"

    write_json_atomic(path, {"value": 1})

    assert json.loads(path.read_text(encoding="utf-8")) == {"value": 1}
    assert list(path.parent.glob("*.tmp")) == []


def test_file_sha256_changes_with_content(tmp_path: Path):
    path = tmp_path / "source.pdf"
    path.write_bytes(b"first")
    first = file_sha256(path)

    path.write_bytes(b"second")

    assert len(first) == 64
    assert file_sha256(path) != first


def test_build_cache_key_is_stable_and_uses_every_part():
    first = build_cache_key("pdf", "renderer", "180")

    assert first == build_cache_key("pdf", "renderer", "180")
    assert first != build_cache_key("pdf", "renderer", "120")
