import logging
import shutil
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, Response as FastAPIResponse
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.catalog.languages import get_language
from app.db.session import get_session
from app.models import Node, Translation
from app.pipeline.ingestion import IngestionError, IngestionService
from app.schemas.translation import (
    TranslationCreate,
    TranslationNodeUpdate,
    TranslationQueue,
    TranslationRead,
)
from app.services.overview import overview_summaries
from app.services.queue import (
    QUEUED,
    active_translation,
    queue_position,
    queue_positions,
    waiting_translations,
)
from app.services.storage import create_translation_dir
from app.services.storage import safe_child

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/translations", tags=["translations"])
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def _error(status_code: int, code: str, message: str, field: str | None = None) -> HTTPException:
    detail = {"code": code, "message": message}
    if field:
        detail["field"] = field
    return HTTPException(status_code=status_code, detail=detail)


def _language_or_error(code: str):
    try:
        return get_language(code)
    except KeyError as exc:
        raise _error(422, "unsupported_language", "不支持的目标语言", "target_language_code") from exc


def _new_translation(
    *,
    title: str,
    source_kind: str,
    source_value: str,
    target_language_code: str,
    auto_overview: bool = False,
) -> Translation:
    language = _language_or_error(target_language_code)
    return Translation(
        title=title,
        source_kind=source_kind,
        source_value=source_value,
        target_language_code=language.code,
        target_language_name_zh=language.zh_name,
        target_language_name_en=language.en_name,
        status="queued",
        progress=0,
        auto_overview=auto_overview,
    )


def _flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "on", "yes"}


def _read(
    translation: Translation,
    position: int | None = None,
    overview: tuple[str | None, str] | None = None,
) -> TranslationRead:
    model = TranslationRead.model_validate(translation, from_attributes=True)
    model.queue_position = position
    if overview is not None:
        model.overview_headline, model.overview_status = overview
    return model


def _read_queued(
    session: Session,
    translation: Translation,
    positions: dict[str, int] | None = None,
    overview: tuple[str | None, str] | None = None,
) -> TranslationRead:
    if translation.status != QUEUED:
        return _read(translation, overview=overview)
    place = positions.get(translation.id) if positions is not None else None
    if place is None:
        place = queue_position(session, translation.id)
    return _read(translation, place, overview)


def _completed_translation_or_error(
    request: Request,
    session: Session,
    translation_id: str,
) -> tuple[Translation, Path]:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    if translation.status != "completed":
        raise _error(409, "translation_not_completed", "论文翻译尚未完成")
    paper_dir = create_translation_dir(request.app.state.settings.data_dir, translation_id)
    return translation, paper_dir


async def _create_from_request(request: Request, session: Session) -> Translation:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        language_code = str(form.get("target_language_code", "")).strip()
        upload = form.get("file")
        if not language_code:
            raise _error(422, "missing_language", "请选择目标语言", "target_language_code")
        if upload is None or not hasattr(upload, "read"):
            raise _error(422, "missing_file", "请选择 PDF 文件", "file")
        data = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise _error(413, "file_too_large", "PDF 文件不能超过 100 MB", "file")
        if not data.startswith(b"%PDF-"):
            raise _error(422, "invalid_pdf", "上传文件不是有效的 PDF", "file")
        filename = Path(upload.filename or "paper.pdf").name
        translation = _new_translation(
            title=Path(filename).stem or "待解析论文",
            source_kind="upload",
            source_value=filename,
            target_language_code=language_code,
            auto_overview=_flag(form.get("generate_overview")),
        )
        session.add(translation)
        session.flush()
        paper_dir = create_translation_dir(request.app.state.settings.data_dir, translation.id)
        try:
            IngestionService().ingest_bytes(data, filename, paper_dir)
        except IngestionError as exc:
            raise _error(422, "invalid_pdf", str(exc), "file") from exc
        translation.source_pdf_path = "source.pdf"
        return translation

    try:
        payload = TranslationCreate.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        message = "请求参数无效"
        if isinstance(exc, ValidationError) and exc.errors():
            message = str(exc.errors()[0].get("msg", message))
        raise _error(422, "invalid_translation", message) from exc

    title = (
        Path(urlparse(payload.source_value).path).stem
        if payload.source_kind == "url"
        else Path(payload.source_value).stem
    )
    translation = _new_translation(
        title=title or "待解析论文",
        source_kind=payload.source_kind,
        source_value=payload.source_value,
        target_language_code=payload.target_language_code,
        auto_overview=payload.generate_overview,
    )
    session.add(translation)
    return translation


@router.post("", response_model=TranslationRead, status_code=status.HTTP_202_ACCEPTED)
async def create_translation(
    request: Request,
    session: Session = Depends(get_session),
) -> TranslationRead:
    translation = await _create_from_request(request, session)
    session.commit()
    session.refresh(translation)
    return _read_queued(session, translation)


@router.get("/queue", response_model=TranslationQueue)
def get_translation_queue(session: Session = Depends(get_session)) -> TranslationQueue:
    active = active_translation(session)
    waiting = waiting_translations(session)
    return TranslationQueue(
        active=_read(active) if active is not None else None,
        waiting=[
            _read(translation, position)
            for position, translation in enumerate(waiting, start=1)
        ],
    )


@router.get("", response_model=list[TranslationRead])
def list_translations(
    node_id: str | None = None,
    uncategorized: bool = False,
    search: str | None = None,
    session: Session = Depends(get_session),
) -> list[TranslationRead]:
    statement = select(Translation)
    if uncategorized:
        statement = statement.where(Translation.node_id.is_(None))
    elif node_id is not None:
        statement = statement.where(Translation.node_id == node_id)
    if search and search.strip():
        statement = statement.where(Translation.title.ilike(f"%{search.strip()}%"))
    positions = queue_positions(session)
    translations = list(
        session.scalars(statement.order_by(Translation.created_at.desc()))
    )
    summaries = overview_summaries(session, [translation.id for translation in translations])
    return [
        _read_queued(session, translation, positions, summaries.get(translation.id))
        for translation in translations
    ]


@router.get("/{translation_id}", response_model=TranslationRead)
def get_translation(
    translation_id: str,
    session: Session = Depends(get_session),
) -> TranslationRead:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    summaries = overview_summaries(session, [translation_id])
    return _read_queued(session, translation, overview=summaries.get(translation_id))


@router.patch("/{translation_id}", response_model=TranslationRead)
def update_translation(
    translation_id: str,
    payload: TranslationNodeUpdate,
    session: Session = Depends(get_session),
) -> TranslationRead:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    if payload.node_id is not None and session.get(Node, payload.node_id) is None:
        raise _error(422, "node_not_found", "节点不存在", "node_id")
    translation.node_id = payload.node_id
    session.commit()
    session.refresh(translation)
    return _read_queued(session, translation)


@router.post(
    "/{translation_id}/retry",
    response_model=TranslationRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_translation(
    translation_id: str,
    session: Session = Depends(get_session),
) -> TranslationRead:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    if translation.status != "failed":
        raise _error(409, "translation_not_failed", "只有失败的翻译任务可以重试")
    translation.status = "queued"
    translation.progress = 0
    translation.error_message = None
    translation.completed_at = None
    session.commit()
    session.refresh(translation)
    return _read_queued(session, translation)


@router.delete("/{translation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_translation(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FastAPIResponse:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")

    cancelling = translation.status == QUEUED
    if not cancelling and translation.status not in {"completed", "failed"}:
        raise _error(
            409,
            "translation_not_deletable",
            "任务正在执行，不能删除",
        )

    papers_root = (request.app.state.settings.data_dir / "papers").resolve()
    paper_dir = (papers_root / translation.id).resolve()
    if not paper_dir.is_relative_to(papers_root):
        raise _error(500, "invalid_translation_path", "论文目录无效")

    # Remove the row before touching the disk, and only if it still holds the
    # status we checked: a queued job deleted here is claimed by the worker in
    # the same instant otherwise, leaving a running job whose files are gone.
    removable = {QUEUED} if cancelling else {"completed", "failed"}
    removed = session.execute(
        delete(Translation).where(
            Translation.id == translation.id,
            Translation.status.in_(removable),
        )
    ).rowcount
    if removed != 1:
        session.rollback()
        if cancelling:
            raise _error(
                409,
                "translation_already_started",
                "任务已经开始执行，无法取消排队",
            )
        raise _error(
            409,
            "translation_not_deletable",
            "只有已完成或失败的论文可以删除",
        )
    session.commit()

    # The record is gone, so a leftover directory is garbage rather than data
    # loss; a locked file must not turn a successful delete into a 500.
    if paper_dir.exists():
        try:
            shutil.rmtree(paper_dir, ignore_errors=True)
        except BaseException:  # noqa: BLE001 - never fail the request over cleanup
            logger.warning("could not remove %s after deleting the record", paper_dir, exc_info=True)
        if paper_dir.exists():
            # Windows keeps locked files; without this line the leftover is
            # invisible — no row to manage it and no log to explain it.
            logger.warning("paper directory survived deletion: %s", paper_dir)
    return FastAPIResponse(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{translation_id}/source.pdf")
def get_source_pdf(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FileResponse:
    _translation, paper_dir = _completed_translation_or_error(request, session, translation_id)
    path = paper_dir / "source.pdf"
    if not path.is_file():
        raise _error(404, "source_pdf_missing", "原文 PDF 不存在")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{translation_id}.pdf",
        content_disposition_type="inline",
    )


@router.get("/{translation_id}/translated.md")
def get_translated_markdown(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FileResponse:
    _translation, paper_dir = _completed_translation_or_error(request, session, translation_id)
    path = paper_dir / "translated.md"
    if not path.is_file():
        raise _error(404, "translated_markdown_missing", "译文 Markdown 不存在")
    return FileResponse(
        path,
        media_type="text/markdown; charset=utf-8",
        filename=f"{translation_id}.md",
    )


@router.get("/{translation_id}/assets/{asset_name:path}")
def get_translation_asset(
    translation_id: str,
    asset_name: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FileResponse:
    _translation, paper_dir = _completed_translation_or_error(request, session, translation_id)
    try:
        path = safe_child(paper_dir / "assets", asset_name)
    except ValueError as exc:
        raise _error(404, "asset_not_found", "图片资源不存在") from exc
    if not path.is_file():
        raise _error(404, "asset_not_found", "图片资源不存在")
    return FileResponse(path, filename=path.name)


@router.get("/{translation_id}/export")
def export_translation(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FastAPIResponse:
    _translation, paper_dir = _completed_translation_or_error(request, session, translation_id)
    markdown_path = paper_dir / "translated.md"
    if not markdown_path.is_file():
        raise _error(404, "translated_markdown_missing", "译文 Markdown 不存在")

    archive_buffer = BytesIO()
    with ZipFile(archive_buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.write(markdown_path, "translated.md")
        overview_path = paper_dir / "overview.md"
        if overview_path.is_file():
            archive.write(overview_path, "overview.md")
        assets_dir = paper_dir / "assets"
        if assets_dir.is_dir():
            for asset_path in assets_dir.rglob("*"):
                if asset_path.is_file():
                    archive.write(asset_path, asset_path.relative_to(paper_dir).as_posix())
    headers = {"content-disposition": f'attachment; filename="translation-{translation_id}.zip"'}
    return FastAPIResponse(archive_buffer.getvalue(), media_type="application/zip", headers=headers)
