from time import monotonic

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.overview_config import BACKEND_API, BACKEND_OFF, OverviewSettings
from app.db.session import get_session
from app.models import OverviewSection, PaperOverview, Translation
from app.pipeline.overview_model import ApiTextModel, OverviewModelError
from app.schemas.overview import (
    ModelApiConfigUpdate,
    ModelApiTestPayload,
    ModelApiTestResult,
    ModelListRead,
    OverviewConfigRead,
    OverviewCreate,
    OverviewPlan,
    OverviewPlanSection,
    OverviewRead,
    OverviewSectionRead,
)
from app.services.app_settings import load_overrides, save_overrides
from app.services.overview import STATUS_COMPLETED, STATUS_PENDING, OverviewBusy, OverviewService
from app.services.storage import create_translation_dir

router = APIRouter(tags=["overview"])


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _service(request: Request) -> OverviewService:
    service = getattr(request.app.state, "overview_service", None)
    if service is None:
        raise _error(503, "overview_unavailable", "导读服务未启动")
    return service


def _read(session: Session, overview: PaperOverview) -> OverviewRead:
    sections = list(
        session.scalars(
            select(OverviewSection)
            .where(OverviewSection.overview_id == overview.id)
            .order_by(OverviewSection.order_index)
        )
    )
    return OverviewRead(
        translation_id=overview.translation_id,
        status=overview.status,
        backend=overview.backend,
        model=overview.model,
        prompt_version=overview.prompt_version,
        headline=overview.headline,
        authors=overview.authors,
        venue=overview.venue,
        narrative_md=overview.narrative_md,
        spoken_short=overview.spoken_short,
        spoken_long=overview.spoken_long,
        degraded=overview.degraded,
        error_message=overview.error_message,
        call_count=len(sections) + 2,
        created_at=overview.created_at,
        completed_at=overview.completed_at,
        sections=[
            OverviewSectionRead(
                order_index=section.order_index,
                heading=section.heading,
                role=section.role,
                page_start=section.page_start,
                page_end=section.page_end,
                target_chars=section.target_chars,
                content_md=section.content_md,
                quote=section.quote,
                status=section.status,
                error_message=section.error_message,
            )
            for section in sections
        ],
    )


def _plan(translation_id: str, overview, outline) -> OverviewPlan:
    return OverviewPlan(
        translation_id=translation_id,
        status=overview.status,
        call_count=outline.call_count,
        body_chars=outline.body_chars,
        target_chars=outline.target_chars,
        sections=[
            OverviewPlanSection(
                order_index=section.order_index,
                heading=section.heading,
                role=section.role,
                target_chars=section.target_chars,
                page_start=section.page_start,
                page_end=section.page_end,
            )
            for section in outline.sections
        ],
    )


def _config_payload(
    service: OverviewService,
    settings: OverviewSettings,
    source: str,
) -> OverviewConfigRead:
    key = settings.api_key
    return OverviewConfigRead(
        enabled=service.enabled(settings),
        backend=settings.backend,
        provider_label=settings.provider_label,
        model=settings.model,
        missing=settings.missing(),
        api_base=settings.api_base,
        api_key_set=bool(key),
        api_key_hint=f"…{key[-4:]}" if len(key) >= 4 else "",
        reasoning_effort=settings.reasoning_effort,
        source=source,
    )


def _source_label(session: Session) -> str:
    overrides = load_overrides(session)
    return (
        "ui"
        if any(name in overrides for name in ("api_base", "api_key", "model"))
        else "env"
    )


@router.get("/overview/config", response_model=OverviewConfigRead)
def get_overview_config(
    request: Request,
    session: Session = Depends(get_session),
) -> OverviewConfigRead:
    service = _service(request)
    return _config_payload(service, service.resolve(session), _source_label(session))


@router.put("/overview/config", response_model=OverviewConfigRead)
def update_overview_config(
    request: Request,
    payload: ModelApiConfigUpdate,
    session: Session = Depends(get_session),
) -> OverviewConfigRead:
    service = _service(request)
    values: dict[str, str | None] = {
        "api_base": payload.api_base,
        "model": payload.model,
        "reasoning_effort": payload.reasoning_effort,
    }
    # An empty key field means "leave the saved key alone": the form never receives
    # the key back, so requiring it on every save would force the user to re-enter it.
    if payload.clear_api_key:
        values["api_key"] = None
    elif payload.api_key.strip():
        values["api_key"] = payload.api_key
    if payload.max_chars is not None:
        values["max_chars"] = str(payload.max_chars)
    save_overrides(session, values)

    current = service.resolve(session)
    complete = bool(current.api_base and current.api_key and current.model)
    save_overrides(session, {"backend": BACKEND_API if complete else BACKEND_OFF})
    session.commit()

    return _config_payload(service, service.resolve(session), _source_label(session))


@router.get("/overview/config/models", response_model=ModelListRead)
def list_provider_models(
    request: Request,
    api_base: str | None = None,
    session: Session = Depends(get_session),
) -> ModelListRead:
    service = _service(request)
    settings = service.resolve(session)
    base = (api_base or settings.api_base or "").rstrip("/")
    if not base:
        raise _error(409, "api_base_missing", "先填写接口地址")
    if not settings.api_key:
        raise _error(409, "api_key_missing", "先保存密钥")
    try:
        with httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            response = client.get(
                f"{base}/models",
                headers={"authorization": f"Bearer {settings.api_key}"},
            )
    except httpx.HTTPError as exc:
        raise _error(502, "models_unreachable", f"无法连接接口：{exc}") from exc
    if response.status_code in {401, 403}:
        raise _error(401, "api_key_invalid", "密钥无效或没有权限")
    if response.status_code >= 400:
        raise _error(502, "models_unavailable", f"接口返回 HTTP {response.status_code}")
    try:
        payload = response.json()
        models = [
            str(item["id"])
            for item in payload.get("data", [])
            if isinstance(item, dict) and item.get("id")
        ]
    except (ValueError, AttributeError, TypeError) as exc:
        raise _error(502, "models_unreadable", "接口返回的模型列表无法解析") from exc
    return ModelListRead(models=models)


@router.post("/overview/config/test", response_model=ModelApiTestResult)
def test_overview_config(
    request: Request,
    payload: ModelApiTestPayload | None = Body(default=None),
    session: Session = Depends(get_session),
) -> ModelApiTestResult:
    service = _service(request)
    settings = service.resolve(session)
    base = ((payload.api_base if payload else "") or settings.api_base).rstrip("/")
    key = (payload.api_key if payload else "") or settings.api_key
    model = (payload.model if payload else "") or settings.model
    if not (base and key and model):
        return ModelApiTestResult(ok=False, message="接口地址、密钥、模型名都要有值")
    started = monotonic()
    try:
        preview = ApiTextModel(
            base_url=base,
            api_key=key,
            model=model,
            timeout=90.0,
            reasoning_effort=settings.reasoning_effort,
        ).complete(system="你在做连通性检查。", user="只回复两个字：可以", max_tokens=4_000)
    except OverviewModelError as exc:
        return ModelApiTestResult(
            ok=False,
            message=str(exc),
            latency_ms=int((monotonic() - started) * 1000),
            model=model,
        )
    return ModelApiTestResult(
        ok=True,
        message="连接正常",
        latency_ms=int((monotonic() - started) * 1000),
        model=model,
        preview=preview[:80],
    )


@router.get("/translations/{translation_id}/overview", response_model=OverviewRead)
def get_overview(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> OverviewRead:
    overview = session.scalar(
        select(PaperOverview).where(PaperOverview.translation_id == translation_id)
    )
    if overview is None:
        raise _error(404, "overview_not_found", "这篇论文还没有导读")
    return _read(session, overview)


@router.get("/translations/{translation_id}/overview/plan", response_model=OverviewPlan)
def get_overview_plan(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> OverviewPlan:
    """Call count and section list before anything is generated or sent."""
    service = _service(request)
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    if translation.status != "completed":
        raise _error(409, "translation_not_completed", "论文翻译尚未完成")
    try:
        outline = service.plan(translation)
    except ValueError as exc:
        raise _error(409, "overview_not_ready", str(exc)) from exc
    return OverviewPlan(
        translation_id=translation_id,
        status=STATUS_PENDING,
        call_count=outline.call_count,
        body_chars=outline.body_chars,
        target_chars=outline.target_chars,
        sections=[
            OverviewPlanSection(
                order_index=section.order_index,
                heading=section.heading,
                role=section.role,
                target_chars=section.target_chars,
                page_start=section.page_start,
                page_end=section.page_end,
            )
            for section in outline.sections
        ],
    )


@router.post(
    "/translations/{translation_id}/overview",
    response_model=OverviewPlan,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_overview(
    translation_id: str,
    request: Request,
    payload: OverviewCreate | None = None,
    session: Session = Depends(get_session),
) -> OverviewPlan:
    service = _service(request)
    if not service.enabled(service.resolve(session)):
        raise _error(409, "overview_disabled", "导读功能未配置模型接口")
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    if translation.status != "completed":
        raise _error(409, "translation_not_completed", "论文翻译尚未完成")

    force = bool(payload.force) if payload else False
    try:
        overview, outline = service.prepare(session, translation, force=force)
    except ValueError as exc:
        raise _error(409, "overview_not_ready", str(exc)) from exc
    session.commit()
    session.refresh(overview)

    if overview.status == STATUS_COMPLETED and not force:
        return _plan(translation_id, overview, outline)

    try:
        service.start(overview.id)
    except OverviewBusy as exc:
        raise _error(409, "overview_busy", str(exc)) from exc
    return _plan(translation_id, overview, outline)


@router.post(
    "/translations/{translation_id}/overview/sections/{order_index}",
    response_model=OverviewPlan,
    status_code=status.HTTP_202_ACCEPTED,
)
def regenerate_section(
    translation_id: str,
    order_index: int,
    request: Request,
    session: Session = Depends(get_session),
) -> OverviewPlan:
    service = _service(request)
    if not service.enabled(service.resolve(session)):
        raise _error(409, "overview_disabled", "导读功能未配置模型接口")
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")

    try:
        overview, outline = service.prepare(session, translation)
    except ValueError as exc:
        raise _error(409, "overview_not_ready", str(exc)) from exc

    section = session.scalar(
        select(OverviewSection).where(
            OverviewSection.overview_id == overview.id,
            OverviewSection.order_index == order_index,
        )
    )
    if section is None:
        raise _error(404, "overview_section_not_found", "这一节不存在")
    section.status = STATUS_PENDING
    section.content_md = None
    section.quote = None
    section.error_message = None
    overview.status = STATUS_PENDING
    session.commit()
    session.refresh(overview)

    try:
        service.start(overview.id)
    except OverviewBusy as exc:
        raise _error(409, "overview_busy", str(exc)) from exc
    return _plan(translation_id, overview, outline)


@router.get("/translations/{translation_id}/overview.md")
def get_overview_markdown(
    translation_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FileResponse:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文记录不存在")
    path = create_translation_dir(
        request.app.state.settings.data_dir, translation_id
    ) / "overview.md"
    if not path.is_file():
        raise _error(404, "overview_markdown_missing", "导读尚未生成")
    return FileResponse(
        path,
        media_type="text/markdown; charset=utf-8",
        filename=f"{translation_id}-overview.md",
    )
