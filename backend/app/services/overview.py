"""Orchestration for paper overview generation.

Deliberately outside the translation worker: an overview is network-bound, has its
own state, and must never be able to fail a translation. Each section is a durable
unit, so a retry regenerates only what is missing.
"""

import hashlib
import logging
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.overview_config import OverviewSettings
from app.models import OverviewSection, PaperOverview, Translation, utc_now
from app.pipeline.glossary import load_glossary
from app.pipeline.overview import (
    MAX_OVERSHOOT,
    MIN_FILL,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    NARRATIVE_SHARE,
    Outline,
    OutlineSection,
    build_narrative_prompt,
    build_outline,
    build_page_lookup,
    build_quote_repair_prompt,
    build_section_prompt,
    build_spoken_prompt,
    cjk_count,
    flag_unverified_numbers,
    parse_spoken,
    quote_is_anchored,
    split_quote,
)
from app.pipeline.overview_model import ApiTextModel, OverviewModelError, TextModel
from app.pipeline.overview_writer import render_overview_markdown, write_overview_artifacts
from app.services.storage import create_translation_dir

logger = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
_GENERATABLE = (STATUS_PENDING, STATUS_FAILED, "unanchored")


class OverviewDisabled(RuntimeError):
    pass


class OverviewBusy(RuntimeError):
    pass


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _max_tokens(target_chars: int) -> int:
    # Chinese output runs roughly 1.5 tokens per character, and a reasoning model
    # adds its thinking on top of that before emitting any content.
    return max(6_000, min(20_000, int(target_chars * 4) + 3_000))


def _length_reminder(prompt: str, section: OutlineSection, chars: int) -> str:
    """One corrective retry when the draft misses the length band in either direction."""
    if chars < section.target_chars * MIN_FILL:
        note = (
            f"（上一版只有 {chars} 个汉字，明显不足。请扩展到约 "
            f"{section.target_chars} 个汉字，补充这一节的关键环节，不要靠重复凑字数。）"
        )
    else:
        note = (
            f"（上一版 {chars} 个汉字，超过了 {round(section.target_chars * 1.15)} 字的上限。"
            "请压到上限以内：删掉复述性的细节、成串的对照数字和重复表述，"
            "保留因果链、关键判断和最后那行原文引用。）"
        )
    return f"{prompt}\n\n{note}"


def _first_sentence(text: str) -> str | None:
    stripped = text.strip()
    if not stripped:
        return None
    for index, character in enumerate(stripped):
        if character in "。！？!?":
            return stripped[: index + 1][:300]
        if index >= 299:
            break
    return stripped[:300]


class OverviewService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        data_dir: Path,
        project_root: Path,
        settings: OverviewSettings,
        model_factory: Callable[[], TextModel] | None = None,
        max_workers: int = 3,
    ) -> None:
        self.session_factory = session_factory
        self.data_dir = Path(data_dir)
        self.project_root = Path(project_root)
        self.settings = settings
        self._model_factory = model_factory
        self.max_workers = max(1, max_workers)
        self._running: set[str] = set()
        self._lock = Lock()
        self._missing_numbers: dict[str, dict[int, list[str]]] = {}
        self._glossary: Any | None = None
        self._glossary_loaded = False

    def _terms_for(self, text: str) -> dict[str, str]:
        with self._lock:
            if not self._glossary_loaded:
                self._glossary_loaded = True
                try:
                    self._glossary = load_glossary(project_root=self.project_root)
                except Exception:  # noqa: BLE001 - glossary is an enhancement, not a gate
                    self._glossary = None
            glossary = self._glossary
        if glossary is None:
            return {}
        terms: dict[str, str] = {}
        try:
            for match in glossary.matches(text, "zh"):
                terms.setdefault(match.source, match.translation)
        except Exception:  # noqa: BLE001
            return {}
        return terms

    # ---------------------------------------------------------------- lifecycle

    def recover(self) -> None:
        with self.session_factory() as session:
            for row in session.scalars(
                select(PaperOverview).where(PaperOverview.status == STATUS_RUNNING)
            ):
                row.status = STATUS_PENDING
                row.error_message = None
            session.commit()

    def enabled(self, settings: OverviewSettings) -> bool:
        return settings.enabled or self._model_factory is not None

    def resolve(self, session: Session) -> OverviewSettings:
        """Effective configuration: saved UI values first, environment second."""
        from app.services.app_settings import effective_settings

        return effective_settings(session, self.settings)

    def _model(self, settings: OverviewSettings) -> TextModel:
        if self._model_factory is not None:
            return self._model_factory()
        if not settings.enabled:
            raise OverviewDisabled("导读功能尚未配置模型接口")
        return ApiTextModel(
            base_url=settings.api_base,
            api_key=settings.api_key,
            model=settings.model,
            reasoning_effort=settings.reasoning_effort,
        )

    # ------------------------------------------------------------------ outline

    def _paper_dir(self, translation_id: str) -> Path:
        return create_translation_dir(self.data_dir, translation_id)

    def _load_outline(self, translation_id: str) -> Outline:
        paper_dir = self._paper_dir(translation_id)
        source_path = paper_dir / "source.md"
        if not source_path.is_file():
            raise ValueError("source.md 不存在，无法生成导读")
        text = source_path.read_text(encoding="utf-8")
        outline = build_outline(text, build_page_lookup(paper_dir / "analysis" / "ocr"))
        if not outline.sections:
            raise ValueError("这篇论文没有解析出可导读的章节")
        return outline

    def _source_hash(self, translation_id: str) -> str:
        text = (self._paper_dir(translation_id) / "source.md").read_text(encoding="utf-8")
        return _digest(text)

    def plan(self, translation: Translation) -> Outline:
        """The outline only: no rows, no requests, so the UI can show the cost."""
        if translation.status != "completed":
            raise ValueError("论文翻译尚未完成，无法生成导读")
        return self._load_outline(translation.id)

    # ------------------------------------------------------------------ prepare

    def prepare(
        self,
        session: Session,
        translation: Translation,
        *,
        force: bool = False,
    ) -> tuple[PaperOverview, Outline]:
        if translation.status != "completed":
            raise ValueError("论文翻译尚未完成，无法生成导读")
        outline = self._load_outline(translation.id)
        digest = self._source_hash(translation.id)
        settings = self.resolve(session)
        model_name = settings.model or "fake"

        overview = session.scalar(
            select(PaperOverview).where(PaperOverview.translation_id == translation.id)
        )
        if overview is None:
            overview = PaperOverview(
                translation_id=translation.id,
                status=STATUS_PENDING,
                backend=settings.backend,
                model=model_name,
                prompt_version=PROMPT_VERSION,
                source_hash=digest,
                output_language_code=translation.target_language_code,
            )
            session.add(overview)
            session.flush()

        # A different source, prompt, or model makes every stored guide stale. The
        # translation is untouched either way.
        stale = (
            overview.source_hash != digest
            or overview.prompt_version != PROMPT_VERSION
            or overview.model != model_name
        )
        if stale or force:
            for row in list(overview.sections):
                session.delete(row)
            session.flush()

        if len(overview.sections) != len(outline.sections):
            for row in list(overview.sections):
                session.delete(row)
            session.flush()
            overview.sections = []  # type: ignore[assignment]

        if not overview.sections:
            for section in outline.sections:
                session.add(
                    OverviewSection(
                        overview_id=overview.id,
                        order_index=section.order_index,
                        heading=section.heading,
                        role=section.role,
                        page_start=section.page_start,
                        page_end=section.page_end,
                        source_hash=_digest(section.text),
                        target_chars=section.target_chars,
                        status=STATUS_PENDING,
                    )
                )
            session.flush()

        overview.backend = settings.backend
        overview.model = model_name
        overview.prompt_version = PROMPT_VERSION
        overview.source_hash = digest
        overview.output_language_code = translation.target_language_code
        overview.authors = outline.authors
        overview.venue = outline.venue
        if force or stale or overview.status == STATUS_FAILED:
            overview.error_message = None
            if overview.status == STATUS_FAILED or force or stale:
                overview.status = STATUS_PENDING
        session.flush()
        return overview, outline

    # --------------------------------------------------------------------- run

    def start(self, overview_id: str) -> bool:
        with self._lock:
            if overview_id in self._running:
                raise OverviewBusy("这篇论文的导读正在生成")
            self._running.add(overview_id)
        Thread(target=self._run, args=(overview_id,), name="paper-overview", daemon=True).start()
        return True

    def auto_start(self, translation_id: str) -> None:
        """Run the overview for a translation that was created with the checkbox on.

        Called from the worker right after a translation completes. Everything that
        can go wrong here is a skip, not an error: the feature may be unconfigured,
        the paper may have no usable sections, or a guide may already exist.
        """
        overview_id: str | None = None
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            if translation is None or not translation.auto_overview:
                return
            if translation.status != STATUS_COMPLETED:
                return
            if not self.enabled(self.resolve(session)):
                logger.info("overview skipped for %s: backend not configured", translation_id)
                return
            existing = session.scalar(
                select(PaperOverview).where(PaperOverview.translation_id == translation_id)
            )
            if existing is not None and existing.status in {
                STATUS_PENDING,
                STATUS_RUNNING,
                STATUS_COMPLETED,
            }:
                return
            try:
                overview, _outline = self.prepare(session, translation)
            except ValueError as exc:
                logger.info("overview skipped for %s: %s", translation_id, exc)
                return
            session.commit()
            overview_id = overview.id
        if overview_id is None:
            return
        try:
            self.start(overview_id)
        except OverviewBusy:
            logger.info("overview already running for %s", translation_id)

    def _run(self, overview_id: str) -> None:
        try:
            with self.session_factory() as session:
                overview = session.get(PaperOverview, overview_id)
                if overview is None:
                    return
                translation_id = overview.translation_id
                overview.status = STATUS_RUNNING
                overview.error_message = None
                session.commit()

            outline = self._load_outline(translation_id)
            with self.session_factory() as session:
                settings = self.resolve(session)
            model = self._model(settings)
            title = outline.title

            with self.session_factory() as session:
                pending = [
                    row.order_index
                    for row in session.scalars(
                        select(OverviewSection)
                        .where(OverviewSection.overview_id == overview_id)
                        .order_by(OverviewSection.order_index)
                    )
                    if row.status not in {STATUS_COMPLETED}
                ]

            missing: dict[int, list[str]] = {}
            if pending:
                failures: list[str] = []
                fatal: Exception | None = None
                abort = Event()
                pending_sections = [
                    section for section in outline.sections if section.order_index in pending
                ]
                with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                    # Sliding window instead of submitting everything at once: the
                    # pool would dispatch every queued section before the first
                    # failure could be seen, which is exactly the money we are
                    # trying to save when a key is rejected.
                    queue = list(pending_sections)
                    running: dict[Future, OutlineSection] = {}

                    def submit_next() -> None:
                        while queue and len(running) < self.max_workers and not abort.is_set():
                            section = queue.pop(0)
                            running[
                                pool.submit(
                                    self._generate_section,
                                    overview_id,
                                    section,
                                    title,
                                    model,
                                    missing,
                                    abort,
                                )
                            ] = section

                    submit_next()
                    while running and fatal is None:
                        done, _pending = wait(running, return_when=FIRST_COMPLETED)
                        for future in done:
                            section = running.pop(future)
                            try:
                                future.result()
                            except OverviewModelError as exc:
                                failures.append(f"第 {section.order_index + 1} 节：{exc}")
                                # A rejected key or a wrong model name fails every
                                # remaining section identically. Stopping here saves
                                # the rest of the calls instead of paying for 7 more
                                # 401s.
                                if not exc.retryable:
                                    abort.set()
                                    fatal = exc
                                    break
                            except Exception as exc:  # noqa: BLE001
                                failures.append(f"第 {section.order_index + 1} 节：{exc}")
                        submit_next()
                if fatal is not None:
                    raise OverviewModelError(f"接口不可用，已停止后续章节：{fatal}")
                if failures and len(failures) == len(pending):
                    raise OverviewModelError("所有章节都生成失败：" + "；".join(failures[:3]))

            self._missing_numbers[overview_id] = missing
            self._finish(overview_id, outline, model, settings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("overview %s failed: %s", overview_id, exc)
            self._mark_failed(overview_id, exc)
        finally:
            with self._lock:
                self._running.discard(overview_id)

    def _generate_section(
        self,
        overview_id: str,
        section: OutlineSection,
        title: str,
        model: TextModel,
        missing: dict[int, list[str]],
        abort: Event | None = None,
    ) -> None:
        if abort is not None and abort.is_set():
            # Another section already proved the endpoint is unusable (bad key,
            # unknown model). Spend nothing on this one.
            return
        glossary = self._terms_for(section.text)
        prompt = build_section_prompt(
            section,
            title=title,
            glossary=dict(list(glossary.items())[:40]),
        )
        raw = model.complete(
            system=SYSTEM_PROMPT, user=prompt, max_tokens=_max_tokens(section.target_chars)
        )
        content, quote = split_quote(raw)

        chars = cjk_count(content)
        if chars < section.target_chars * MIN_FILL or chars > section.target_chars * MAX_OVERSHOOT:
            raw = model.complete(
                system=SYSTEM_PROMPT,
                user=_length_reminder(prompt, section, chars),
                max_tokens=_max_tokens(section.target_chars),
            )
            content, quote = split_quote(raw)

        anchored = quote_is_anchored(quote, section.text)
        if not anchored:
            repaired = self._repair_quote(model, section)
            if repaired is not None:
                quote = repaired
                anchored = True

        content, dropped = flag_unverified_numbers(content, section.text)
        if dropped:
            missing[section.order_index] = dropped

        with self.session_factory() as session:
            row = session.scalar(
                select(OverviewSection).where(
                    OverviewSection.overview_id == overview_id,
                    OverviewSection.order_index == section.order_index,
                )
            )
            if row is None:
                return
            row.content_md = content
            row.quote = quote
            row.status = STATUS_COMPLETED if anchored else "unanchored"
            row.error_message = None if anchored else "未能从本节原文中找到引文"
            row.source_hash = _digest(section.text)
            session.commit()

    def _repair_quote(self, model: TextModel, section: OutlineSection) -> str | None:
        try:
            raw = model.complete(
                system=SYSTEM_PROMPT,
                user=build_quote_repair_prompt(section.text),
                max_tokens=2_000,
            )
        except OverviewModelError:
            return None
        _content, quote = split_quote(raw)
        return quote if quote_is_anchored(quote, section.text) else None

    def _finish(
        self,
        overview_id: str,
        outline: Outline,
        model: TextModel,
        settings: OverviewSettings,
    ) -> None:
        with self.session_factory() as session:
            overview = session.get(PaperOverview, overview_id)
            if overview is None:
                return
            translation_id = overview.translation_id
            source_hash = overview.source_hash
            snapshot = [
                {
                    "order_index": row.order_index,
                    "heading": row.heading,
                    "role": row.role,
                    "page_start": row.page_start,
                    "page_end": row.page_end,
                    "target_chars": row.target_chars,
                    "content_md": row.content_md,
                    "quote": row.quote,
                    "status": row.status,
                }
                for row in session.scalars(
                    select(OverviewSection)
                    .where(OverviewSection.overview_id == overview_id)
                    .order_by(OverviewSection.order_index)
                )
            ]

        guides = [
            (item["heading"], item["content_md"])
            for item in snapshot
            if item["content_md"]
        ]
        method_guide = next(
            (item["content_md"] for item in snapshot
             if item["role"] == "method" and item["content_md"]),
            "",
        )
        result_guide = next(
            (item["content_md"] for item in snapshot
             if item["role"] == "experiment" and item["content_md"]),
            "",
        )

        narrative = ""
        short = ""
        long = ""
        notices: list[str] = []
        try:
            if guides:
                narrative = model.complete(
                    system=SYSTEM_PROMPT,
                    user=build_narrative_prompt(outline, guides),
                    max_tokens=_max_tokens(
                        max(260, round(NARRATIVE_SHARE * outline.target_chars))
                    ),
                )
            if narrative:
                spoken_user = build_spoken_prompt(
                    outline,
                    narrative,
                    method_guide or narratives_text(guides),
                    result_guide,
                )
                for attempt in range(2):
                    spoken_raw = model.complete(
                        system=SYSTEM_PROMPT,
                        user=spoken_user,
                        # Reasoning is billed inside this budget before any content
                        # appears; 1,600 was enough to truncate the two blocks.
                        max_tokens=8_000,
                    )
                    short, long = parse_spoken(spoken_raw)
                    if short and long:
                        break
                    if attempt == 0:
                        spoken_user = (
                            f"{spoken_user}\n\n"
                            "（上一版没有完整按【30 秒】和【3 分钟】两段输出，"
                            "或其中一段为空。请严格只输出这两个标记及各自内容，"
                            "两段都要写完整。）"
                        )
        except Exception as exc:  # noqa: BLE001
            notices.append(f"总述或汇报速用生成失败：{exc}")

        sections_payload = [
            {
                **{key: value for key, value in item.items() if key != "content_md"},
                "content_md": item["content_md"],
                "chars": cjk_count(item["content_md"] or ""),
            }
            for item in snapshot
        ]
        meta = {
            "model": settings.model or "fake",
            "prompt_version": PROMPT_VERSION,
            "source_hash": source_hash,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        }
        markdown_text = render_overview_markdown(
            title=outline.title,
            authors=outline.authors,
            venue=outline.venue,
            narrative=narrative,
            sections=sections_payload,
            short=short,
            long=long,
            meta=meta,
        )
        dropped = self._missing_numbers.get(overview_id, {})
        payload: dict[str, Any] = {
            "version": 1,
            "backend": settings.backend,
            **meta,
            "title": outline.title,
            "authors": outline.authors,
            "venue": outline.venue,
            "body_chars": outline.body_chars,
            "target_chars": outline.target_chars,
            "degraded": outline.degraded or not narrative,
            "sections": [
                {**section, "missing_numbers": dropped.get(section["order_index"], [])}
                for section in sections_payload
            ],
        }
        write_overview_artifacts(
            self._paper_dir(translation_id),
            markdown_text=markdown_text,
            payload=payload,
        )

        with self.session_factory() as session:
            overview = session.get(PaperOverview, overview_id)
            if overview is None:
                return
            overview.narrative_md = narrative or None
            overview.spoken_short = short or None
            overview.spoken_long = long or None
            overview.headline = _first_sentence(narrative)
            overview.degraded = outline.degraded or not narrative
            overview.status = STATUS_COMPLETED
            overview.completed_at = utc_now()
            overview.error_message = "；".join(notices) or None
            session.commit()

    def _mark_failed(self, overview_id: str, error: Exception) -> None:
        with self.session_factory() as session:
            overview = session.get(PaperOverview, overview_id)
            if overview is None:
                return
            overview.status = STATUS_FAILED
            overview.error_message = str(error)[:2000]
            session.commit()


def narratives_text(guides: list[tuple[str, str]]) -> str:
    return "\n\n".join(text for _heading, text in guides)


def overview_summaries(
    session: Session, translation_ids: list[str]
) -> dict[str, tuple[str | None, str]]:
    """Headline and status per translation, for the library list payload."""
    if not translation_ids:
        return {}
    rows = session.scalars(
        select(PaperOverview).where(PaperOverview.translation_id.in_(translation_ids))
    )
    return {row.translation_id: (row.headline, row.status) for row in rows}
