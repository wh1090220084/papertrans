from pathlib import Path

from PIL import Image
import pymupdf
import pytest
from sqlalchemy import select

from app.catalog.languages import get_language
from app.models import Translation, TranslationBlock
from app.pipeline.contracts import Block
from app.pipeline.ingestion import IngestionError
from app.pipeline.models import LayoutRegion, RenderedPage
from app.pipeline.ocr import XiaomiOcrEngine
from app.pipeline.runner import PaperTranslationPipeline
from app.pipeline.translator import FakeTranslator, TranslationEngine
from app.services.worker import TranslationWorker


def test_pipeline_writes_translated_markdown_and_preserves_image_regions(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="待解析论文",
            source_kind="upload",
            source_value="paper.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    (paper_dir / "assets").mkdir()
    (paper_dir / "assets" / "stale-figure.png").write_bytes(b"stale")
    page_path = tmp_path / "page.png"
    Image.new("RGB", (200, 120), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 200, 120, "Hello [1]")]

    class FakeLayout:
        def detect(self, _page):
            return [
                LayoutRegion("text", (0, 0, 200, 60), 0.9),
                LayoutRegion("figure", (0, 60, 200, 120), 0.9),
            ]

        def unload(self):
            pass

    class FakeOcr:
        def recognize(
            self,
            _page_image,
            region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            assert page.page_number == 1
            assert region.kind == "text"
            return "Hello [1]"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=FakeOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )
    stages: list[tuple[str, int]] = []

    pipeline.run(translation_id, lambda status, progress: stages.append((status, progress)))

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "Xin chào [1]" in markdown
    assert "![Figure](assets/page-0001-figure-0001.png)" in markdown
    assert (paper_dir / "assets" / "page-0001-figure-0001.png").is_file()
    assert not (paper_dir / "assets" / "stale-figure.png").exists()
    assert any(status == "translating" for status, _progress in stages)

    # Every run leaves a per-task log next to its artifacts.
    task_log = (paper_dir / "pipeline.log").read_text(encoding="utf-8")
    assert "stage=rendering done" in task_log
    assert "stage=translating start" in task_log
    assert "# summary" in task_log

    # Every run leaves a per-task log next to its artifacts.
    task_log = (paper_dir / "pipeline.log").read_text(encoding="utf-8")
    assert "stage=rendering done" in task_log
    assert "stage=translating start" in task_log
    assert "# summary" in task_log
    assert [progress for _status, progress in stages] == sorted(
        progress for _status, progress in stages
    )


def test_pipeline_translates_continuation_once_after_joining_pages(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Continuation paper",
            source_kind="upload",
            source_value="continuation.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_paths = [tmp_path / "page-1.png", tmp_path / "page-2.png"]
    for page_path in page_paths:
        Image.new("RGB", (200, 120), "white").save(page_path)

    class ContinuationRenderer:
        def render(self, _pdf_path, _output_dir):
            return [
                RenderedPage(1, page_paths[0], 200, 120, ""),
                RenderedPage(2, page_paths[1], 200, 120, ""),
            ]

    class ContinuationLayout:
        cache_version = "continuation-layout-v1"

        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 200, 120), 1.0)]

        def unload(self):
            pass

    class ContinuationOcr:
        cache_version = "continuation-ocr-v1"

        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            if page.page_number == 1:
                return "The online HD map con-"
            return "struction continues."

        def unload(self):
            pass

    class RecordingTranslator:
        def __init__(self):
            self.calls: list[str] = []

        def translate(self, text, _target):
            self.calls.append(text)
            return f"译:{text}"

    translator = RecordingTranslator()
    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=ContinuationRenderer(),
        layout_detector=ContinuationLayout(),
        ocr_engine=ContinuationOcr(),
        translator=TranslationEngine(translator),
    )

    pipeline.run(translation_id)

    assert translator.calls == ["The online HD map construction continues."]
    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "译:The online HD map construction continues." in markdown


def test_pipeline_fails_when_required_ocr_raises(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Scanned paper",
            source_kind="upload",
            source_value="scan.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "scan.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class FakeLayout:
        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class BrokenOcr:
        def recognize(
            self,
            _page_image,
            _region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            raise RuntimeError("OCR model failed")

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=BrokenOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    with pytest.raises(RuntimeError, match="OCR model failed"):
        pipeline.run(translation_id)


def test_pipeline_uses_xiaomi_ocr_instead_of_layout_text(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="OCR priority paper",
            source_kind="upload",
            source_value="ocr.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "ocr-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class FakeLayout:
        def detect(self, _page):
            return [
                LayoutRegion("text", (0, 0, 100, 100), 1.0, "PP stale text"),
            ]

        def unload(self):
            pass

    class PrimaryOcr:
        def recognize(
            self,
            _page_image,
            region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            assert region.kind == "text"
            return "Xiaomi recognized text"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=PrimaryOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "Xiaomi recognized text" in markdown
    assert "PP stale text" not in markdown


def test_pipeline_converts_tikz_block_to_figure_crop(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="TikZ diagram paper",
            source_kind="upload",
            source_value="tikz.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "tikz-page.png"
    Image.new("RGB", (200, 120), "white").save(page_path)
    tikz = "\n".join(
        [
            r"\begin{tikzpicture}[scale=0.5]",
            r"\draw[thick,->] (0,0) -- (10,0) node[right] {$x$};",
            r"\end{tikzpicture}",
        ]
    )

    class TikzRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 200, 120, "")]

    class TikzLayout:
        cache_version = "tikz-layout-v1"

        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 200, 120), 1.0)]

        def unload(self):
            pass

    class TikzOcr:
        cache_version = "tikz-ocr-v1"

        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            return tikz

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=TikzRenderer(),
        layout_detector=TikzLayout(),
        ocr_engine=TikzOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "![Figure](assets/page-0001-figure-0000.png)" in markdown
    assert r"\begin{tikzpicture}" not in markdown
    assert (paper_dir / "assets" / "page-0001-figure-0000.png").is_file()


def test_prepare_page_keeps_tikz_hallucination_in_title_region(client, tmp_path: Path):
    page_path = tmp_path / "title-page.png"
    Image.new("RGB", (200, 120), "white").save(page_path)
    tikz = r"\begin{tikzpicture}\end{tikzpicture}"

    class TikzOcr:
        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            return tikz

    pipeline = PaperTranslationPipeline(
        session_factory=client.app.state.session_factory,
        data_dir=tmp_path,
        project_root=tmp_path,
        renderer=object(),
        layout_detector=object(),
        ocr_engine=TikzOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()

    records = pipeline._prepare_page(
        RenderedPage(1, page_path, 200, 120, ""),
        [LayoutRegion("title", (0, 0, 200, 120), 1.0)],
        assets_dir,
        tmp_path / "ocr",
        "title-cache-key",
        [],
    )

    record, block = records[0]
    assert record.kind == "title"
    assert record.asset_path is None
    assert block.kind == "title"
    assert block.asset_path is None


def test_pipeline_attaches_pdf_equation_number_to_formula(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Numbered formula paper",
            source_kind="upload",
            source_value="numbered-formula.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    source_pdf = paper_dir / "source.pdf"
    document = pymupdf.open()
    pdf_page = document.new_page(width=200, height=200)
    pdf_page.insert_text((170, 60), "(1)", fontsize=10)
    document.save(source_pdf)
    document.close()
    page_path = tmp_path / "numbered-formula.png"
    Image.new("RGB", (200, 200), "white").save(page_path)

    class FormulaRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 200, 200, "")]

    class FormulaLayout:
        cache_version = "numbered-formula-layout-v1"

        def detect(self, _page):
            return [LayoutRegion("formula", (20, 40, 140, 80), 1.0)]

        def unload(self):
            pass

    class FormulaOcr:
        cache_version = "numbered-formula-ocr-v1"

        def recognize(self, _page_image, region, *, page=None, exclude_bboxes=()):
            assert region.kind == "formula"
            return "$$E=mc^2$$"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FormulaRenderer(),
        layout_detector=FormulaLayout(),
        ocr_engine=FormulaOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "$$\n" + r"E=mc^2 \tag{1}" + "\n$$" in markdown


def test_pipeline_uses_xiaomi_ocr_for_formula_regions(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Formula OCR paper",
            source_kind="upload",
            source_value="formula.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "formula-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class FakeLayout:
        def detect(self, _page):
            return [
                LayoutRegion("formula", (0, 0, 100, 100), 1.0, "$$stale$$"),
            ]

        def unload(self):
            pass

    class FormulaOcr:
        def recognize(
            self,
            _page_image,
            region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            assert region.kind == "formula"
            return "$$E=mc^2$$"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=FormulaOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "$$\nE=mc^2\n$$" in markdown
    assert "$$\n$$stale$$\n$$" not in markdown


def test_pipeline_does_not_fallback_to_page_text_for_table_only_layout(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Table only paper",
            source_kind="upload",
            source_value="table.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "table-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [
                RenderedPage(
                    1,
                    page_path,
                    100,
                    100,
                    "Embedded table cell content must not be OCRed",
                )
            ]

    class FakeLayout:
        def detect(self, _page):
            return [LayoutRegion("table", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class NoOcr:
        def recognize(self, *_args, **_kwargs):
            raise AssertionError("Table content must not be sent to OCR")

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=NoOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "![Table]" in markdown
    assert "Embedded table cell content must not be OCRed" not in markdown


def test_pipeline_strips_markdown_heading_prefix_from_ocr_output(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Heading paper",
            source_kind="upload",
            source_value="heading.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "heading-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class FakeLayout:
        def detect(self, _page):
            return [LayoutRegion("heading", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class HeadingOcr:
        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            return "## 3.2 General Translation"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=HeadingOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")
    assert "## 3.2 General Translation" in markdown
    assert "## ## 3.2 General Translation" not in markdown


def test_pipeline_normalizes_latex_title_and_heading_markdown(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Latex title paper",
            source_kind="upload",
            source_value="latex-title.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "latex-heading-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class LatexRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class LatexLayout:
        cache_version = "latex-layout-v1"

        def detect(self, _page):
            return [
                LayoutRegion("title", (0, 0, 100, 30), 1.0),
                LayoutRegion("heading", (0, 35, 100, 65), 1.0),
                LayoutRegion("text", (0, 70, 100, 100), 1.0),
            ]

        def unload(self):
            pass

    class LatexOcr:
        cache_version = "latex-ocr-v1"

        def recognize(self, _page_image, region, *, page=None, exclude_bboxes=()):
            if region.kind == "title":
                return r"\[\textbf{Normalized title}\]"
            if region.kind == "heading":
                return r"\[\textbf{2} \quad \textbf{Method}\]"
            return "Body"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=LatexRenderer(),
        layout_detector=LatexLayout(),
        ocr_engine=LatexOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    with session_factory() as session:
        stored = session.get(Translation, translation_id)
    markdown = (paper_dir / "translated.md").read_text(encoding="utf-8")

    assert stored.title == "Normalized title"
    assert markdown.startswith("# Normalized title")
    assert "## 2 Method" in markdown
    assert r"\textbf" not in markdown


def test_pipeline_persists_translated_blocks_for_retry(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Retry paper",
            source_kind="upload",
            source_value="retry.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "retry.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class FakeRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "First Second")]

    class FakeLayout:
        def detect(self, _page):
            return [
                LayoutRegion("text", (0, 0, 100, 45), 1.0, "First"),
                LayoutRegion("text", (0, 50, 100, 100), 1.0, "Second"),
            ]

        def unload(self):
            pass

    class RetryOcr:
        def recognize(
            self,
            _page_image,
            region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            return "First" if region.bbox[1] < 50 else "Second"

        def unload(self):
            pass

    class FailOnceTranslator:
        def __init__(self):
            self.fail = True
            self.calls: list[str] = []

        def translate(self, text, _target):
            self.calls.append(text)
            if self.fail and text == "Second":
                raise RuntimeError("translation interrupted")
            return f"translated:{text}"

    translator = FailOnceTranslator()
    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=FakeRenderer(),
        layout_detector=FakeLayout(),
        ocr_engine=RetryOcr(),
        translator=TranslationEngine(translator),
    )

    with pytest.raises(Exception, match="translation interrupted"):
        pipeline.run(translation_id)
    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(TranslationBlock).order_by(TranslationBlock.reading_order)
            )
        )
    assert blocks[0].translated_text == "translated:First"

    translator.fail = False
    translator.calls.clear()
    pipeline.run(translation_id)

    assert "First" not in translator.calls
    assert translator.calls == ["Second"]


def test_pipeline_retranslates_untranslated_text_only_display_copy(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    source_text = r"\[\text{Hello from text-only display math}\]"
    with session_factory() as session:
        translation = Translation(
            title="Text-only display retry",
            source_kind="upload",
            source_value="display-retry.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.flush()
        translation_id = translation.id
        session.add(
            TranslationBlock(
                translation_id=translation_id,
                page_number=1,
                reading_order=0,
                kind="paragraph",
                source_text=source_text,
                translated_text=source_text,
            )
        )
        session.commit()

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "display-retry.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class DisplayRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class DisplayLayout:
        cache_version = "display-retry-layout-v1"

        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class DisplayOcr:
        cache_version = "display-retry-ocr-v1"

        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            return source_text

        def unload(self):
            pass

    class DisplayTranslator:
        def translate(self, text, _target):
            assert text == "Hello from text-only display math"
            return "来自纯文本显示公式的问候"

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=DisplayRenderer(),
        layout_detector=DisplayLayout(),
        ocr_engine=DisplayOcr(),
        translator=TranslationEngine(DisplayTranslator()),
    )

    pipeline.run(translation_id)

    with session_factory() as session:
        stored = session.scalars(
            select(TranslationBlock).where(
                TranslationBlock.translation_id == translation_id
            )
        ).one()

    assert stored.translated_text == "来自纯文本显示公式的问候"


def test_pipeline_defaults_to_pp_structure_gpu(client, tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PAPERTRANS_PP_DEVICE", raising=False)
    model_dir = tmp_path / "xiaomi-research" / "Xiaomi-OCR-0"
    model_dir.mkdir(parents=True)

    pipeline = PaperTranslationPipeline(
        session_factory=client.app.state.session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
    )

    assert pipeline.layout_detector.device == "gpu:0"
    assert isinstance(pipeline.ocr_engine, XiaomiOcrEngine)


def test_pipeline_reuses_saved_layout_on_second_run(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Layout cache paper",
            source_kind="upload",
            source_value="layout.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "layout-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)
    calls = 0

    class StableRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class CountingLayout:
        cache_version = "counting-layout-v1"

        def detect(self, _page):
            nonlocal calls
            calls += 1
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class StableOcr:
        cache_version = "fake-ocr-v1"

        def recognize(
            self,
            _page_image,
            _region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            return "Cached layout text"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=StableRenderer(),
        layout_detector=CountingLayout(),
        ocr_engine=StableOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)
    assert calls == 1

    pipeline.run(translation_id)
    assert calls == 1
    assert (paper_dir / "analysis" / "layout.json").is_file()


def test_pipeline_persists_completed_ocr_page_before_later_page_failure(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Partial OCR paper",
            source_kind="upload",
            source_value="partial.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    first_page = tmp_path / "page-one.png"
    second_page = tmp_path / "page-two.png"
    Image.new("RGB", (100, 100), "white").save(first_page)
    Image.new("RGB", (100, 100), "white").save(second_page)

    class TwoPageRenderer:
        def render(self, _pdf_path, _output_dir):
            return [
                RenderedPage(1, first_page, 100, 100, ""),
                RenderedPage(2, second_page, 100, 100, ""),
            ]

    class TwoPageLayout:
        cache_version = "two-page-layout-v1"

        def detect(self, page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class FailingSecondPageOcr:
        cache_version = "failing-page-ocr-v1"

        def recognize(
            self,
            _page_image,
            _region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            if page.page_number == 2:
                raise RuntimeError("page two failed")
            return "First page"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=TwoPageRenderer(),
        layout_detector=TwoPageLayout(),
        ocr_engine=FailingSecondPageOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    with pytest.raises(RuntimeError, match="page two failed"):
        pipeline.run(translation_id)

    with session_factory() as session:
        blocks = list(session.scalars(select(TranslationBlock)))

    assert [block.source_text for block in blocks] == ["First page"]
    assert (paper_dir / "analysis" / "ocr" / "page-0001.json").is_file()
    assert not (paper_dir / "analysis" / "ocr" / "page-0002.json").exists()


def test_pipeline_reuses_cached_ocr_pages_on_retry(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="OCR retry paper",
            source_kind="upload",
            source_value="ocr-retry.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    first_page = tmp_path / "retry-page-one.png"
    second_page = tmp_path / "retry-page-two.png"
    Image.new("RGB", (100, 100), "white").save(first_page)
    Image.new("RGB", (100, 100), "white").save(second_page)

    class TwoPageRenderer:
        def render(self, _pdf_path, _output_dir):
            return [
                RenderedPage(1, first_page, 100, 100, ""),
                RenderedPage(2, second_page, 100, 100, ""),
            ]

    class TwoPageLayout:
        cache_version = "retry-layout-v1"

        def detect(self, page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class RetryOcr:
        cache_version = "retry-page-ocr-v1"

        def __init__(self):
            self.fail_second_page = True
            self.calls: list[int] = []

        def recognize(
            self,
            _page_image,
            _region,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            self.calls.append(page.page_number)
            if page.page_number == 2 and self.fail_second_page:
                raise RuntimeError("page two failed")
            return f"Page {page.page_number} text"

        def unload(self):
            pass

    class RecordingTranslator:
        def __init__(self):
            self.sources: list[str] = []

        def translate(self, text, _target):
            self.sources.append(text)
            return f"translated:{text}"

    ocr = RetryOcr()
    translator = RecordingTranslator()
    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=TwoPageRenderer(),
        layout_detector=TwoPageLayout(),
        ocr_engine=ocr,
        translator=TranslationEngine(translator),
    )

    with pytest.raises(RuntimeError, match="page two failed"):
        pipeline.run(translation_id)

    ocr.fail_second_page = False
    ocr.calls.clear()
    pipeline.run(translation_id)

    assert ocr.calls == [2]
    assert translator.sources == ["Page 1 text", "Page 2 text"]


def test_pipeline_uses_ocr_recognize_many_for_page(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Batched OCR paper",
            source_kind="upload",
            source_value="batched.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "batched-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class BatchedRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class BatchedLayout:
        cache_version = "batched-layout-v1"

        def detect(self, _page):
            return [
                LayoutRegion("text", (0, 0, 100, 45), 1.0),
                LayoutRegion("text", (0, 50, 100, 100), 1.0),
            ]

        def unload(self):
            pass

    batch_calls: list[list[tuple[float, float, float, float]]] = []

    class BatchedOcr:
        cache_version = "batched-ocr-v1"

        def recognize_many(
            self,
            _page_image,
            regions,
            *,
            page=None,
            exclude_bboxes=(),
        ):
            batch_calls.append([region.bbox for region in regions])
            return ["First batch text", "Second batch text"]

        def recognize(self, *_args, **_kwargs):
            raise AssertionError("runner must prefer recognize_many")

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=BatchedRenderer(),
        layout_detector=BatchedLayout(),
        ocr_engine=BatchedOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    assert batch_calls == [
        [(0, 0, 100, 45), (0, 50, 100, 100)],
    ]


def test_pipeline_batches_ocr_across_pages(client, tmp_path: Path):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Cross page OCR paper",
            source_kind="upload",
            source_value="cross-page.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    first_page = tmp_path / "cross-page-one.png"
    second_page = tmp_path / "cross-page-two.png"
    Image.new("RGB", (100, 100), "white").save(first_page)
    Image.new("RGB", (100, 100), "white").save(second_page)

    class TwoPageRenderer:
        def render(self, _pdf_path, _output_dir):
            return [
                RenderedPage(1, first_page, 100, 100, ""),
                RenderedPage(2, second_page, 100, 100, ""),
            ]

    class TwoPageLayout:
        cache_version = "cross-page-layout-v1"

        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class BatchedOcr:
        cache_version = "cross-page-ocr-v1"

        def __init__(self):
            self.calls: list[list[int]] = []

        def recognize_tasks(self, tasks, *, on_progress=None, on_result=None):
            self.calls.append([task.page.page_number for task in tasks])
            texts = [f"Page {task.page.page_number} text" for task in tasks]
            for index, text in enumerate(texts):
                if on_result is not None:
                    on_result(index, text)
            if on_progress is not None:
                on_progress(len(texts), len(texts))
            return texts

        def unload(self):
            pass

    ocr = BatchedOcr()
    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=TwoPageRenderer(),
        layout_detector=TwoPageLayout(),
        ocr_engine=ocr,
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    assert ocr.calls == [[1, 2]]
    assert (paper_dir / "analysis" / "ocr" / "page-0001.json").is_file()
    assert (paper_dir / "analysis" / "ocr" / "page-0002.json").is_file()

    ocr.calls.clear()
    pipeline.run(translation_id)

    assert ocr.calls == []


def test_pipeline_reruns_layout_when_rendered_page_changes(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Rendered fingerprint paper",
            source_kind="upload",
            source_value="fingerprint.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "fingerprint-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)
    layout_calls = 0

    class StableRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class CountingLayout:
        cache_version = "fingerprint-layout-v1"

        def detect(self, _page):
            nonlocal layout_calls
            layout_calls += 1
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class StableOcr:
        cache_version = "fingerprint-ocr-v1"

        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            return "Fingerprint text"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=StableRenderer(),
        layout_detector=CountingLayout(),
        ocr_engine=StableOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)
    assert layout_calls == 1

    Image.new("RGB", (100, 100), "black").save(page_path)
    pipeline.run(translation_id)

    assert layout_calls == 2


def test_pipeline_removes_blocks_from_pages_missing_after_source_replacement(
    client,
    tmp_path: Path,
):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Shorter source paper",
            source_kind="upload",
            source_value="shorter.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="Chinese",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.flush()
        translation_id = translation.id
        session.add(
            TranslationBlock(
                translation_id=translation_id,
                page_number=2,
                reading_order=0,
                kind="paragraph",
                source_text="Stale second page",
            )
        )
        session.commit()

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "single-page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    class OnePageRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class OnePageLayout:
        cache_version = "one-page-layout-v1"

        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    class OnePageOcr:
        cache_version = "one-page-ocr-v1"

        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            return "Current first page"

        def unload(self):
            pass

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=OnePageRenderer(),
        layout_detector=OnePageLayout(),
        ocr_engine=OnePageOcr(),
        translator=TranslationEngine(FakeTranslator()),
    )

    pipeline.run(translation_id)

    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(TranslationBlock).order_by(TranslationBlock.page_number)
            )
        )

    assert [block.page_number for block in blocks] == [1]
    assert blocks[0].source_text == "Current first page"


def test_visual_crop_adds_edge_padding(tmp_path: Path):
    page_image = tmp_path / "page.png"
    Image.new("RGB", (200, 200), "white").save(page_image)
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()

    relative_path = PaperTranslationPipeline._save_region_crop(
        page_image,
        LayoutRegion("figure", (50, 50, 100, 100), 1.0),
        assets_dir,
        1,
        0,
        "figure",
    )

    with Image.open(tmp_path / relative_path) as cropped:
        assert cropped.width > 50
        assert cropped.height > 50


def test_visual_crop_masks_excluded_regions(tmp_path: Path):
    page_image = tmp_path / "page.png"
    image = Image.new("RGB", (200, 200), "white")
    image.paste((0, 0, 0), (50, 50, 100, 100))
    image.save(page_image)
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()

    relative_path = PaperTranslationPipeline._save_region_crop(
        page_image,
        LayoutRegion(
            "table",
            (20, 20, 140, 140),
            1.0,
            crop_bbox=(10, 10, 150, 150),
            crop_mask_bboxes=((50, 50, 100, 100),),
        ),
        assets_dir,
        1,
        0,
        "table",
    )

    with Image.open(tmp_path / relative_path) as cropped:
        assert cropped.getpixel((60, 60)) == (255, 255, 255)


def _make_release_fixture(client, tmp_path: Path, *, ocr_raises: bool):
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        translation = Translation(
            title="Release paper",
            source_kind="upload",
            source_value="release.pdf",
            source_pdf_path="source.pdf",
            target_language_code="zh",
            target_language_name_zh="中文",
            target_language_name_en="Chinese",
            status="rendering",
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = client.app.state.settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    page_path = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page_path)

    released: dict[str, int] = {"layout": 0, "ocr": 0, "translator": 0}

    class ReleaseRenderer:
        def render(self, _pdf_path, _output_dir):
            return [RenderedPage(1, page_path, 100, 100, "")]

    class ReleaseLayout:
        def detect(self, _page):
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            released["layout"] += 1

    class ReleaseOcr:
        def recognize(self, _page_image, _region, *, page=None, exclude_bboxes=()):
            if ocr_raises:
                raise RuntimeError("OCR model failed")
            return "Hello world."

        def unload(self):
            released["ocr"] += 1

    class ReleaseTranslator:
        def translate(self, text, _target):
            return f"译:{text}"

        def unload(self):
            released["translator"] += 1

    pipeline = PaperTranslationPipeline(
        session_factory=session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=ReleaseRenderer(),
        layout_detector=ReleaseLayout(),
        ocr_engine=ReleaseOcr(),
        translator=TranslationEngine(ReleaseTranslator()),
    )
    return pipeline, translation_id, released


def test_pipeline_releases_models_on_request(client, tmp_path: Path):
    pipeline, translation_id, released = _make_release_fixture(
        client, tmp_path, ocr_raises=False
    )

    pipeline.run(translation_id)
    # ``run`` no longer releases: the worker retries a failed run and a release
    # here meant paying for a fresh 7B load on every retry.
    assert released["translator"] == 0

    pipeline.release()

    # The translator holds the 7B weights, so it has to be released as well.
    assert released["translator"] == 1
    assert released["layout"] >= 1
    assert released["ocr"] >= 1


def test_pipeline_releases_models_when_run_raises(client, tmp_path: Path):
    pipeline, translation_id, released = _make_release_fixture(
        client, tmp_path, ocr_raises=True
    )

    with pytest.raises(RuntimeError, match="OCR model failed"):
        pipeline.run(translation_id)

    # A crashed run must not leave the weights resident once the caller is done.
    pipeline.release()

    assert released["translator"] == 1
    assert released["layout"] >= 1
    assert released["ocr"] >= 1


def test_worker_does_not_retry_errors_that_cannot_heal(client, tmp_path: Path):
    pipeline, translation_id, _released = _make_release_fixture(
        client, tmp_path, ocr_raises=False
    )
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        row = session.get(Translation, translation_id)
        row.status = "queued"
        session.commit()

    calls: list[int] = []

    def failing_run(*_args, **_kwargs):
        calls.append(1)
        raise IngestionError("https://example.com/paper.pdf returned 404")

    pipeline.run = failing_run
    worker = TranslationWorker(session_factory, pipeline)
    worker.process_once()

    assert len(calls) == 1
    with session_factory() as session:
        row = session.get(Translation, translation_id)
    assert row.status == "failed"
    assert "404" in (row.error_message or "")


def test_worker_releases_once_per_task_not_per_retry(client, tmp_path: Path):
    """A retry must reuse the loaded weights instead of reloading them."""
    pipeline, translation_id, released = _make_release_fixture(
        client, tmp_path, ocr_raises=True
    )
    session_factory = client.app.state.session_factory
    with session_factory() as session:
        row = session.get(Translation, translation_id)
        row.status = "queued"
        session.commit()

    worker = TranslationWorker(session_factory, pipeline)
    worker.process_once()

    with session_factory() as session:
        status = session.get(Translation, translation_id).status
    # Two attempts (the worker retries once) but a single release at the end.
    assert status == "failed"
    assert released["translator"] == 1


def test_pipeline_can_keep_models_loaded(client, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PAPERTRANS_KEEP_MODELS_LOADED", "1")
    pipeline, translation_id, released = _make_release_fixture(
        client, tmp_path, ocr_raises=False
    )

    pipeline.run(translation_id)
    pipeline.release()

    assert released["translator"] == 0
    assert released["ocr"] >= 1
def test_stale_translation_is_reusable_only_when_glossary_wording_survives(
    client, tmp_path: Path
):
    class Stub:
        def unload(self):
            pass

        def render(self, _pdf_path, _output_dir):
            return []

        def detect(self, _page):
            return []

        def recognize(self, *_args, **_kwargs):
            return ""

    pipeline = PaperTranslationPipeline(
        session_factory=client.app.state.session_factory,
        data_dir=client.app.state.settings.data_dir,
        project_root=tmp_path,
        renderer=Stub(),
        layout_detector=Stub(),
        ocr_engine=Stub(),
        translator=TranslationEngine(FakeTranslator()),
    )
    chinese = get_language("zh")

    # A block translated before the term was pinned still says 政策优化, so it
    # has to be translated again instead of being reused.
    assert pipeline._translation_is_reusable(
        "Policy optimization details", "策略优化细节", chinese
    )
    assert not pipeline._translation_is_reusable(
        "Policy optimization details", "政策优化细节", chinese
    )
    # Blocks without glossary terms keep the old reuse behaviour.
    assert pipeline._translation_is_reusable("Figure 2 shows", "图 2 显示", chinese)
