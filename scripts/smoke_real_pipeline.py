from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

import pymupdf
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db.base import Base  # noqa: E402
from app.models import Translation  # noqa: E402
from app.pipeline.runner import PaperTranslationPipeline  # noqa: E402


def create_smoke_pdf(path: Path) -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "PaperTrans Formula Smoke Test", fontsize=20)
    page.insert_text((72, 112), "This paper verifies that inline math $x^2 + y^2 = z^2$ stays intact.", fontsize=11)
    page.insert_text((72, 142), "$$E = mc^2$$", fontsize=16)
    page.insert_text((72, 180), "The table below must remain an image.", fontsize=11)
    rect = pymupdf.Rect(72, 205, 430, 285)
    page.draw_rect(rect, color=(0, 0, 0), width=1)
    page.draw_line((72, 235), (430, 235), color=(0, 0, 0), width=1)
    page.insert_text((84, 226), "Method", fontsize=11)
    page.insert_text((240, 226), "Result", fontsize=11)
    page.insert_text((84, 263), "Vision encoder", fontsize=10)
    page.insert_text((240, 263), "Preserved", fontsize=10)
    page.insert_text((72, 310), "Table 1: Table pixels are not translated.", fontsize=10)
    document.save(path)
    document.close()


def main() -> None:
    smoke_id = uuid4().hex
    smoke_dir = ROOT / "data" / "smoke" / smoke_id
    paper_dir = smoke_dir / "papers" / smoke_id
    paper_dir.mkdir(parents=True)
    source_pdf = paper_dir / "source.pdf"
    create_smoke_pdf(source_pdf)

    engine = create_engine(f"sqlite:///{(smoke_dir / 'smoke.db').as_posix()}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    with session_factory() as session:
        translation = Translation(
            id=smoke_id,
            title="待解析论文",
            source_kind="upload",
            source_value="formula-smoke.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="中文",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()

    stages: list[str] = []
    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=smoke_dir,
        project_root=ROOT,
    )
    def on_stage(status: str, progress: int) -> None:
        stages.append(f"{status}:{progress}")
        print(f"stage={status} progress={progress}", flush=True)

    pipeline.run(smoke_id, on_stage)

    markdown_path = paper_dir / "translated.md"
    if not markdown_path.is_file():
        raise RuntimeError("translated.md was not created")
    markdown = markdown_path.read_text(encoding="utf-8")
    assets = list((paper_dir / "assets").glob("*.png"))
    if not assets:
        raise RuntimeError("No preserved figure/table assets were created")
    if "$" not in markdown:
        raise RuntimeError("Formula markers did not survive the pipeline")

    print(f"translation_id={smoke_id}")
    print(f"artifacts={paper_dir}")
    print(f"stages={','.join(stages)}")
    print(f"assets={len(assets)}")
    print("formula_markers=preserved")


if __name__ == "__main__":
    main()
