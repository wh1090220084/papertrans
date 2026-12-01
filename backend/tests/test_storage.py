from pathlib import Path

import pytest

from app.services.storage import create_translation_dir, safe_child


def test_safe_child_accepts_nested_path(tmp_path: Path):
    root = create_translation_dir(tmp_path, "paper-1")
    child = safe_child(root, "assets/figure.png")
    assert child.is_relative_to(root)
    assert child.name == "figure.png"


def test_safe_child_rejects_traversal(tmp_path: Path):
    with pytest.raises(ValueError):
        safe_child(tmp_path, "../outside.pdf")
