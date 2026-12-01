from pathlib import Path


def create_translation_dir(data_dir: Path, translation_id: str) -> Path:
    paper_dir = data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True, exist_ok=True)
    return paper_dir.resolve()


def safe_child(root: Path, relative: str) -> Path:
    resolved_root = Path(root).resolve()
    candidate = (resolved_root / relative).resolve()
    if candidate == resolved_root or not candidate.is_relative_to(resolved_root):
        raise ValueError(f"Path escapes managed directory: {relative}")
    return candidate
