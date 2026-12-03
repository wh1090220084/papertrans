import gc
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Translation, TranslationBlock, utc_now
from app.pipeline.artifacts import (
    build_cache_key,
    file_sha256,
    load_layout_cache,
    load_ocr_cache,
    save_layout_cache,
    save_ocr_cache,
)
from app.pipeline.contracts import Block, BlockKind
from app.pipeline.equations import (
    EquationNumber,
    extract_equation_numbers,
    match_equation_number,
)
from app.pipeline.glossary import load_glossary
from app.pipeline.ingestion import IngestionError, IngestionService
from app.pipeline.markdown import (
    assemble_markdown,
    join_continuation_text,
    normalize_formula_markdown,
    normalize_heading_text,
    should_merge_continuation,
)
from app.pipeline.models import LayoutRegion, RenderedPage
from app.pipeline.ocr import OcrTask, XiaomiOcrEngine
from app.pipeline.pdf import PdfRenderer
from app.pipeline.pp_structure import PPStructureV3Analyzer
from app.pipeline.protect import unwrap_text_only_latex
from app.pipeline.translator import HyMtTranslator, TranslationEngine
from app.schemas.language import Language

StageCallback = Callable[[str, int], None]
_MARKDOWN_HEADING_PREFIX = re.compile(r"^\s{0,3}#{1,6}\s*")
_TIKZ_BLOCK = re.compile(
    r"^\s*\\begin\{tikzpicture\}[\s\S]*\\end\{tikzpicture\}\s*$"
)


def _empty_stage(_status: str, _progress: int) -> None:
    return None


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _normalize_ocr_text(kind: str, text: str) -> str:
    normalized = text.strip()
    if kind in {"title", "heading"}:
        normalized = _MARKDOWN_HEADING_PREFIX.sub("", normalized)
    return normalized


class PaperTranslationPipeline:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        data_dir: Path,
        project_root: Path,
        renderer: PdfRenderer | None = None,
        layout_detector: PPStructureV3Analyzer | None = None,
        ocr_engine: XiaomiOcrEngine | None = None,
        translator: TranslationEngine | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.data_dir = Path(data_dir)
        self.project_root = Path(project_root)
        self.renderer = renderer or PdfRenderer(dpi=180)
        if layout_detector is None:
            layout_detector = PPStructureV3Analyzer(
                device=os.environ.get("PAPERTRANS_PP_DEVICE", "gpu:0")
            )
        self.layout_detector = layout_detector
        if ocr_engine is None:
            ocr_engine = XiaomiOcrEngine(
                self.project_root / "xiaomi-research" / "Xiaomi-OCR-0",
                device=os.environ.get("PAPERTRANS_XIAOMI_DEVICE"),
                batch_size=_env_int("PAPERTRANS_XIAOMI_OCR_BATCH_SIZE", 12),
            )
        self.ocr_engine = ocr_engine
        self.translate_batch_size = _env_int("PAPERTRANS_TRANSLATE_BATCH", 8)
        self.glossary = load_glossary(project_root=self.project_root)
        self.translator = translator or TranslationEngine(
            HyMtTranslator(self.project_root / "Tencent-Hunyuan" / "Hy-MT3-7B"),
            batch_size=self.translate_batch_size,
            glossary=self.glossary,
        )
        self.keep_models_loaded = _env_flag("PAPERTRANS_KEEP_MODELS_LOADED")

    def run(
        self,
        translation_id: str,
        on_stage: StageCallback = _empty_stage,
    ) -> None:
        """Process one paper and always hand the VRAM back when done.

        The pipeline instance is created once per server process, so every model
        it touches stays reachable through ``self`` until it is explicitly
        dropped. Releasing in ``finally`` covers the failure path too: a crashed
        run used to keep both the OCR and the translation weights resident.
        """
        try:
            self._run(translation_id, on_stage)
        finally:
            self._release_models()

    def _run(
        self,
        translation_id: str,
        on_stage: StageCallback = _empty_stage,
    ) -> None:
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            if translation is None:
                raise RuntimeError(f"Translation not found: {translation_id}")
            paper_dir = self.data_dir / "papers" / translation.id
            source_path = paper_dir / "source.pdf"
            if not source_path.is_file():
                on_stage("downloading" if translation.source_kind == "url" else "rendering", 5)
                ingestion = IngestionService()
                try:
                    ingested = ingestion.ingest(
                        translation.source_kind,
                        translation.source_value,
                        paper_dir,
                    )
                except IngestionError:
                    raise
                finally:
                    ingestion.close()
                translation.source_pdf_path = "source.pdf"
                translation.source_value = ingested.canonical_source
                if translation.title == "待解析论文":
                    translation.title = ingested.title
                session.commit()

            language = Language(
                code=translation.target_language_code,
                en_name=translation.target_language_name_en,
                zh_name=translation.target_language_name_zh,
            )

        on_stage("rendering", 10)
        pages = self.renderer.render(source_path, paper_dir / "rendered")
        equation_numbers = extract_equation_numbers(source_path, pages)

        on_stage("layout", 15)
        detected, layout_cache_key = self._layout_or_detect(
            source_path,
            pages,
            paper_dir / "analysis" / "layout.json",
        )
        on_stage("layout", 20)
        records = self._recognize_pages(
            translation_id,
            pages,
            detected,
            paper_dir,
            layout_cache_key,
            equation_numbers,
            language,
            on_stage,
        )
        records = self._merge_source_continuations(records)
        self._release_ocr_models()

        translated_records: list[tuple[TranslationBlock, Block]] = []
        text_records = [
            (record, block)
            for record, block in records
            if record.kind not in {"figure", "table", "formula"}
        ]
        pending = [
            (record, block)
            for record, block in text_records
            if (record.source_text or "").strip() and not record.translated_text
        ]
        total_text = max(1, len(text_records))
        done_text = len(text_records) - len(pending)
        for start in range(0, len(pending), self.translate_batch_size):
            chunk = pending[start : start + self.translate_batch_size]
            texts = [(record.source_text or "") for record, _block in chunk]
            try:
                translations = self.translator.translate_blocks(texts, language)
            except Exception:
                # A batch can fail as a whole (one bad row, or the batch no
                # longer fits in VRAM). Retry block by block so the blocks that
                # do succeed stay saved for the next attempt.
                for record, _block in chunk:
                    record.translated_text = self.translator.translate_block(
                        record.source_text or "", language
                    )
                    self._save_translated_block(record)
                    done_text += 1
                    on_stage("translating", 35 + round(50 * done_text / total_text))
                continue
            for (record, _block), translated_text in zip(chunk, translations, strict=True):
                record.translated_text = translated_text
                self._save_translated_block(record)
            done_text += len(chunk)
            on_stage("translating", 35 + round(50 * done_text / total_text))

        for record, block in records:
            if record.kind in {"figure", "table", "formula"}:
                translated_records.append((record, block))
                continue
            translated_records.append(
                (record, self._translated_block(block, record.translated_text))
            )

        on_stage("assembling", 90)
        first_title = next(
            (
                record.translated_text or record.source_text
                for record, _block in translated_records
                if record.kind == "title" and (record.translated_text or record.source_text)
            ),
            None,
        )
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            raw_title = first_title or translation.title
            title = normalize_heading_text(raw_title) or raw_title
            translation.title = title
            asset_prefix = ""
            translated_markdown = assemble_markdown(
                title,
                [block for _record, block in translated_records],
                asset_prefix,
            )
            source_markdown = assemble_markdown(
                title,
                [
                    Block(
                        kind=block.kind,
                        source_text=block.source_text,
                        translated_text=None,
                        asset_path=block.asset_path,
                        page_number=record.page_number,
                    )
                    for record, block in translated_records
                ],
                asset_prefix,
            )
            (paper_dir / "translated.md").write_text(translated_markdown, encoding="utf-8")
            (paper_dir / "source.md").write_text(source_markdown, encoding="utf-8")
            translation.updated_at = utc_now()
            session.commit()

    def _layout_or_detect(
        self,
        source_path: Path,
        pages: list[RenderedPage],
        cache_path: Path,
    ) -> tuple[dict[int, list[LayoutRegion]], str]:
        analyzer_version = str(
            getattr(
                self.layout_detector,
                "cache_version",
                type(self.layout_detector).__name__,
            )
        )
        render_signature = build_cache_key(
            file_sha256(source_path),
            str(getattr(self.renderer, "cache_version", type(self.renderer).__name__)),
            str(getattr(self.renderer, "dpi", "")),
            *(
                f"{page.page_number}:{page.width}:{page.height}:"
                f"{file_sha256(page.image_path)}"
                for page in pages
            ),
        )
        cache_key = build_cache_key(
            render_signature,
            analyzer_version,
            "layout-v2",
        )
        cached = load_layout_cache(
            cache_path,
            cache_key,
            expected_page_numbers=[page.page_number for page in pages],
        )
        if cached is not None:
            return cached, cache_key

        detect_pdf = getattr(self.layout_detector, "detect_pdf", None)
        detect_many = getattr(self.layout_detector, "detect_many", None)
        if callable(detect_pdf):
            detected = detect_pdf(source_path, pages)
        elif callable(detect_many):
            detected = detect_many(pages)
        else:
            detected = {page.page_number: self.layout_detector.detect(page) for page in pages}
        detected = self._with_page_text_fallback(pages, detected)
        save_layout_cache(cache_path, cache_key, detected)
        return detected, cache_key

    @staticmethod
    def _with_page_text_fallback(
        pages: list[RenderedPage],
        detected: dict[int, list[LayoutRegion]],
    ) -> dict[int, list[LayoutRegion]]:
        normalized = dict(detected)
        for page in pages:
            if not normalized.get(page.page_number) and page.text:
                normalized[page.page_number] = [
                    LayoutRegion(
                        kind="text",
                        bbox=(0, 0, page.width, page.height),
                        confidence=1.0,
                        text=page.text,
                    )
                ]
        return normalized

    def _load_prior_blocks(
        self,
        translation_id: str,
    ) -> dict[tuple[int, int], tuple[str | None, str | None]]:
        with self.session_factory() as session:
            return {
                (block.page_number, block.reading_order): (
                    block.source_text,
                    block.translated_text,
                )
                for block in session.scalars(
                    select(TranslationBlock).where(
                        TranslationBlock.translation_id == translation_id
                    )
                )
            }

    def _save_page_blocks(
        self,
        translation_id: str,
        page_number: int,
        records: list[tuple[TranslationBlock, Block]],
        prior: dict[tuple[int, int], tuple[str | None, str | None]],
        language: Language,
    ) -> None:
        with self.session_factory() as session:
            session.execute(
                delete(TranslationBlock).where(
                    TranslationBlock.translation_id == translation_id,
                    TranslationBlock.page_number == page_number,
                )
            )
            for record, _block in records:
                prior_source, prior_translation = prior.get(
                    (record.page_number, record.reading_order),
                    (None, None),
                )
                if (
                    prior_source == record.source_text
                    and prior_translation
                    and self._translation_is_reusable(
                        record.source_text,
                        prior_translation,
                        language,
                    )
                ):
                    record.translated_text = prior_translation
                record.translation_id = translation_id
                session.add(record)
            session.commit()

    def _merge_source_continuations(
        self,
        records: list[tuple[TranslationBlock, Block]],
    ) -> list[tuple[TranslationBlock, Block]]:
        merged: list[tuple[TranslationBlock, Block]] = []
        changed_ids: set[str] = set()
        deleted_ids: set[str] = set()
        for record, block in records:
            current_block = Block(
                kind=block.kind,
                source_text=block.source_text,
                translated_text=None,
                asset_path=block.asset_path,
                page_number=block.page_number,
            )
            merge_index: int | None = None
            for index in range(len(merged) - 1, -1, -1):
                previous_record, previous_block = merged[index]
                if previous_record.kind in {"title", "heading"}:
                    break
                if should_merge_continuation(previous_block, current_block):
                    merge_index = index
                    break
            if merge_index is None:
                merged.append((record, current_block))
                continue

            previous_record, previous_block = merged[merge_index]
            source_text = join_continuation_text(
                previous_block.source_text or "",
                current_block.source_text or "",
            )
            previous_record.source_text = source_text
            previous_record.translated_text = None
            merged[merge_index] = (
                previous_record,
                Block(
                    kind=previous_block.kind,
                    source_text=source_text,
                    translated_text=None,
                    asset_path=previous_block.asset_path,
                    page_number=previous_block.page_number,
                ),
            )
            if previous_record.id is not None:
                changed_ids.add(previous_record.id)
            if record.id is not None:
                deleted_ids.add(record.id)

        if changed_ids or deleted_ids:
            with self.session_factory() as session:
                for record_id in changed_ids:
                    stored = session.get(TranslationBlock, record_id)
                    matching = next(
                        record
                        for record, _block in merged
                        if record.id == record_id
                    )
                    if stored is not None:
                        stored.source_text = matching.source_text
                        stored.translated_text = None
                for record_id in deleted_ids:
                    stored = session.get(TranslationBlock, record_id)
                    if stored is not None:
                        session.delete(stored)
                session.commit()
        return merged

    def _translation_is_reusable(
        self,
        source_text: str | None,
        translated_text: str | None,
        language: Language,
    ) -> bool:
        if not translated_text:
            return False
        if source_text and translated_text.strip() == source_text.strip():
            if unwrap_text_only_latex(source_text) != source_text:
                return False
        # A block written before a term was added to the glossary still carries
        # the old wording, so it has to be translated again. Checking for the
        # pinned wording is the only signal stored per block.
        for match in self.glossary.matches(source_text or "", language.code):
            if match.translation not in translated_text:
                return False
        return True

    def _save_translated_block(self, record: TranslationBlock) -> None:
        with self.session_factory() as session:
            stored = session.get(TranslationBlock, record.id)
            if stored is None:
                raise RuntimeError(f"Translation block disappeared: {record.id}")
            stored.translated_text = record.translated_text
            session.commit()

    def _recognize_pages(
        self,
        translation_id: str,
        pages: list[RenderedPage],
        detected: dict[int, list[LayoutRegion]],
        paper_dir: Path,
        layout_cache_key: str,
        equation_numbers: dict[int, list[EquationNumber]],
        language: Language,
        on_stage: StageCallback,
    ) -> list[tuple[TranslationBlock, Block]]:
        records: list[tuple[TranslationBlock, Block]] = []
        prior = self._load_prior_blocks(translation_id)
        self._delete_orphan_blocks(
            translation_id,
            {page.page_number for page in pages},
        )
        ocr_version = str(
            getattr(
                self.ocr_engine,
                "cache_version",
                type(self.ocr_engine).__name__,
            )
        )
        ocr_cache_key = build_cache_key(
            layout_cache_key,
            ocr_version,
            "ocr-v1",
        )
        assets_dir = paper_dir / "assets"
        if assets_dir.exists():
            shutil.rmtree(assets_dir)
        assets_dir.mkdir(parents=True, exist_ok=True)
        total_pages = max(1, len(pages))

        self._prefill_ocr(
            pages,
            detected,
            paper_dir / "analysis" / "ocr",
            ocr_cache_key,
            on_stage,
        )

        for page_index, page in enumerate(pages):
            regions = self._page_regions(page, detected)

            page_records = self._prepare_page(
                page,
                regions,
                assets_dir,
                paper_dir / "analysis" / "ocr",
                ocr_cache_key,
                equation_numbers.get(page.page_number, []),
            )
            self._save_page_blocks(
                translation_id,
                page.page_number,
                page_records,
                prior,
                language,
            )
            records.extend(page_records)
            on_stage(
                "ocr",
                23 + round(10 * (page_index + 1) / total_pages),
            )

        return records

    def _page_regions(
        self,
        page: RenderedPage,
        detected: dict[int, list[LayoutRegion]],
    ) -> list[LayoutRegion]:
        regions = detected.get(page.page_number, [])
        if not regions and page.text:
            return [
                LayoutRegion(
                    kind="text",
                    bbox=(0, 0, page.width, page.height),
                    confidence=1.0,
                    text=page.text,
                )
            ]
        return regions

    def _text_regions(
        self,
        regions: list[LayoutRegion],
    ) -> list[tuple[int, LayoutRegion, BlockKind]]:
        return [
            (order, region, self._block_kind(region.kind))
            for order, region in enumerate(regions)
            if region.kind not in {"figure", "table"}
        ]

    def _prefill_ocr(
        self,
        pages: list[RenderedPage],
        detected: dict[int, list[LayoutRegion]],
        ocr_cache_dir: Path,
        ocr_cache_key: str,
        on_stage: StageCallback,
    ) -> None:
        """Recognise every uncached region before building any page.

        Running OCR inside the page loop capped a batch at whatever one page
        held - the median is seven regions - so most model calls ran with a
        batch of four and paid the vision prefill over and over. Collecting the
        tasks across pages lets one call carry a full batch.
        """
        pending: list[OcrTask] = []
        plans: list[tuple[int, list[tuple[int, LayoutRegion, BlockKind]], Path]] = []
        for page in pages:
            regions = self._page_regions(page, detected)
            text_regions = self._text_regions(regions)
            cache_path = ocr_cache_dir / f"page-{page.page_number:04d}.json"
            cached = load_ocr_cache(
                cache_path,
                ocr_cache_key,
                page.page_number,
                len(text_regions),
            )
            if cached is not None:
                continue
            if not text_regions:
                save_ocr_cache(
                    cache_path,
                    ocr_cache_key,
                    page.page_number,
                    0,
                    [],
                )
                continue
            if self.ocr_engine is None:
                raise RuntimeError("Xiaomi OCR is required for text blocks")
            visual_bboxes = tuple(
                region.bbox
                for region in regions
                if region.kind in {"figure", "table"}
            )
            plans.append((page.page_number, text_regions, cache_path))
            pending.extend(
                OcrTask(
                    page_image=page.image_path,
                    region=region,
                    exclude_bboxes=visual_bboxes,
                    page=page,
                )
                for _order, region, _kind in text_regions
            )

        if not pending:
            return

        # 每页填满就落盘：后续某页识别失败时，前面成功的页已经留在缓存里，
        # 重试不必从头再跑一遍。
        states: dict[int, dict] = {}
        index_map: list[tuple[int, int]] = []
        for page_number, text_regions, cache_path in plans:
            states[page_number] = {
                "texts": ["" for _ in text_regions],
                "kinds": [kind for _order, _region, kind in text_regions],
                "cache_path": cache_path,
                "filled": 0,
            }
            index_map.extend(
                (page_number, offset) for offset in range(len(text_regions))
            )

        def flush(page_number: int) -> None:
            state = states[page_number]
            kinds: list[BlockKind] = state["kinds"]
            save_ocr_cache(
                state["cache_path"],
                ocr_cache_key,
                page_number,
                len(kinds),
                [
                    _normalize_ocr_text(kind, text)
                    for kind, text in zip(kinds, state["texts"], strict=True)
                ],
            )

        def on_result(index: int, source_text: str) -> None:
            page_number, offset = index_map[index]
            state = states[page_number]
            state["texts"][offset] = source_text
            state["filled"] += 1
            if state["filled"] == len(state["kinds"]):
                flush(page_number)

        total = len(pending)
        on_stage("ocr", 23)
        try:
            self._recognize_tasks(
                pending,
                lambda done, _total: on_stage("ocr", 23 + round(10 * done / total)),
                on_result,
            )
        except Exception:
            # 某一页识别失败不该让已经识别完的页白跑：后面逐页构建时会命中缓存，
            # 失败的那页会再走一次并在这里按原有语义抛出。
            pass

    def _recognize_tasks(
        self,
        tasks: list[OcrTask],
        on_progress: Callable[[int, int], None],
        on_result: Callable[[int, str], None],
    ) -> list[str]:
        recognize_tasks = getattr(self.ocr_engine, "recognize_tasks", None)
        if callable(recognize_tasks):
            return recognize_tasks(
                tasks,
                on_progress=on_progress,
                on_result=on_result,
            )

        # Engines without cross-page batching: keep the old page-by-page path.
        by_page: dict[Path, list[int]] = {}
        for index, task in enumerate(tasks):
            by_page.setdefault(task.page_image, []).append(index)
        results = ["" for _task in tasks]
        done = 0
        for page_image, indices in by_page.items():
            page_tasks = [tasks[index] for index in indices]
            regions = [task.region for task in page_tasks]
            exclude_bboxes = page_tasks[0].exclude_bboxes
            page = page_tasks[0].page
            recognize_many = getattr(self.ocr_engine, "recognize_many", None)
            if callable(recognize_many):
                texts = recognize_many(
                    page_image,
                    regions,
                    page=page,
                    exclude_bboxes=exclude_bboxes,
                )
            else:
                texts = [
                    self.ocr_engine.recognize(
                        page_image,
                        region,
                        page=page,
                        exclude_bboxes=exclude_bboxes,
                    )
                    for region in regions
                ]
            for index, text in zip(indices, texts, strict=True):
                results[index] = text
                on_result(index, text)
            done += len(indices)
            on_progress(done, len(tasks))
        return results

    def _delete_orphan_blocks(
        self,
        translation_id: str,
        page_numbers: set[int],
    ) -> None:
        with self.session_factory() as session:
            statement = delete(TranslationBlock).where(
                TranslationBlock.translation_id == translation_id
            )
            if page_numbers:
                statement = statement.where(
                    TranslationBlock.page_number.not_in(page_numbers)
                )
            session.execute(statement)
            session.commit()

    def _prepare_page(
        self,
        page: RenderedPage,
        regions: list[LayoutRegion],
        assets_dir: Path,
        ocr_cache_dir: Path,
        ocr_cache_key: str,
        equation_numbers: list[EquationNumber],
    ) -> list[tuple[TranslationBlock, Block]]:
        visual_bboxes = tuple(
            region.bbox
            for region in regions
            if region.kind in {"figure", "table"}
        )
        text_regions = self._text_regions(regions)
        cache_path = ocr_cache_dir / f"page-{page.page_number:04d}.json"
        texts = load_ocr_cache(
            cache_path,
            ocr_cache_key,
            page.page_number,
            len(text_regions),
        )
        if texts is None:
            if text_regions and self.ocr_engine is None:
                raise RuntimeError("Xiaomi OCR is required for text blocks")
            recognize_many = getattr(self.ocr_engine, "recognize_many", None)
            if callable(recognize_many):
                raw_texts = recognize_many(
                    page.image_path,
                    [region for _order, region, _kind in text_regions],
                    page=page,
                    exclude_bboxes=visual_bboxes,
                )
            else:
                raw_texts = [
                    self.ocr_engine.recognize(
                        page.image_path,
                        region,
                        page=page,
                        exclude_bboxes=visual_bboxes,
                    )
                    for _order, region, _kind in text_regions
                ]
            texts = [
                _normalize_ocr_text(kind, source_text)
                for (_order, _region, kind), source_text in zip(
                    text_regions,
                    raw_texts,
                    strict=True,
                )
            ]
            save_ocr_cache(
                cache_path,
                ocr_cache_key,
                page.page_number,
                len(text_regions),
                texts,
            )

        texts_by_order = {
            order: texts[index]
            for index, (order, _region, _kind) in enumerate(text_regions)
        }
        page_records: list[tuple[TranslationBlock, Block]] = []
        used_equation_numbers: set[int] = set()
        for order, region in enumerate(regions):
            kind = self._block_kind(region.kind)
            asset_rel: str | None = None
            source_text: str | None = None
            if kind in {"figure", "table"}:
                asset_rel = self._save_region_crop(
                    page.image_path,
                    region,
                    assets_dir,
                    page.page_number,
                    order,
                    "figure" if kind == "figure" else "table",
                )
            else:
                source_text = texts_by_order[order]
                if (
                    kind == "paragraph"
                    and source_text
                    and _TIKZ_BLOCK.fullmatch(source_text)
                ):
                    kind = "figure"
                    source_text = None
                    asset_rel = self._save_region_crop(
                        page.image_path,
                        region,
                        assets_dir,
                        page.page_number,
                        order,
                        "figure",
                    )
                elif kind == "formula":
                    equation = match_equation_number(
                        region.bbox,
                        [
                            candidate
                            for candidate in equation_numbers
                            if candidate.number not in used_equation_numbers
                        ],
                    )
                    source_text = normalize_formula_markdown(
                        source_text,
                        equation_number=equation.number if equation else None,
                    )
                    if equation is not None:
                        used_equation_numbers.add(equation.number)

            block = Block(
                kind=kind,
                source_text=source_text,
                translated_text=None,
                asset_path=asset_rel,
                page_number=page.page_number,
            )
            record = TranslationBlock(
                page_number=page.page_number,
                reading_order=order,
                kind=kind,
                source_text=source_text,
                asset_path=asset_rel,
                bounding_box_json="[" + ",".join(str(value) for value in region.bbox) + "]",
                confidence=region.confidence,
            )
            page_records.append((record, block))
        return page_records

    @staticmethod
    def _block_kind(kind: str) -> BlockKind:
        if kind == "text":
            return "paragraph"
        return kind  # type: ignore[return-value]

    @staticmethod
    def _translated_block(block: Block, translated_text: str | None) -> Block:
        return Block(
            kind=block.kind,
            source_text=block.source_text,
            translated_text=translated_text,
            asset_path=block.asset_path,
            page_number=block.page_number,
        )

    @staticmethod
    def _save_region_crop(
        page_image: Path,
        region: LayoutRegion,
        assets_dir: Path,
        page_number: int,
        order: int,
        label: str,
    ) -> str:
        relative_path = f"assets/page-{page_number:04d}-{label}-{order:04d}.png"
        output_path = assets_dir.parent / relative_path
        with Image.open(page_image) as image:
            if region.crop_bbox is not None:
                crop_box = region.crop_bbox
            else:
                x1, y1, x2, y2 = region.bbox
                padding_x = max(16, min(24, round(image.width * 0.015)))
                padding_y = max(16, min(24, round(image.height * 0.015)))
                crop_box = (
                    max(0, round(x1) - padding_x),
                    max(0, round(y1) - padding_y),
                    min(image.width, round(x2) + padding_x),
                    min(image.height, round(y2) + padding_y),
                )
            crop = image.crop(tuple(round(value) for value in crop_box))
            if region.crop_mask_bboxes:
                draw = ImageDraw.Draw(crop)
                for mask_box in region.crop_mask_bboxes:
                    x1 = max(crop_box[0], round(mask_box[0]) - 2)
                    y1 = max(crop_box[1], round(mask_box[1]) - 2)
                    x2 = min(crop_box[2], round(mask_box[2]) + 2)
                    y2 = min(crop_box[3], round(mask_box[3]) + 2)
                    if x2 <= x1 or y2 <= y1:
                        continue
                    draw.rectangle(
                        (
                            x1 - round(crop_box[0]),
                            y1 - round(crop_box[1]),
                            x2 - round(crop_box[0]),
                            y2 - round(crop_box[1]),
                        ),
                        fill="white",
                    )
            crop.save(output_path)
        return relative_path

    def _release_models(self) -> None:
        self._release_ocr_models()
        if not self.keep_models_loaded:
            self._release_translation_model()

    def _release_ocr_models(self) -> None:
        unload_layout = getattr(self.layout_detector, "unload", None)
        if callable(unload_layout):
            unload_layout()
        if self.ocr_engine is not None:
            unload_ocr = getattr(self.ocr_engine, "unload", None)
            if callable(unload_ocr):
                unload_ocr()
        self._clear_cuda_cache()

    def _release_translation_model(self) -> None:
        unload = getattr(self.translator, "unload", None)
        if callable(unload):
            unload()
        self._clear_cuda_cache()

    @staticmethod
    def _clear_cuda_cache() -> None:
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass
