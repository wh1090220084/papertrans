"""Endpoints for pushing a finished paper to CSDN."""

from __future__ import annotations

import json
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import get_session
from app.models import PublishRecord, Translation
from app.schemas.publish import (
    CsdnCheckRead,
    CsdnConfigRead,
    CsdnConfigUpdate,
    PublishRecordRead,
    PublishRequest,
)
from app.services.csdn_client import CsdnAuthError, CsdnClient, CsdnError
from app.services.csdn_publish import PublishError, publish
from app.services.publish_settings import cookie_hint, load_csdn, save_csdn

router = APIRouter(tags=["publish"])

ENV_COOKIE = "PAPERTRANS_CSDN_COOKIE"


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _cookie(session: Session) -> str:
    stored = load_csdn(session).get("csdn_cookie", "")
    return stored or os.environ.get(ENV_COOKIE, "").strip()


def _tags(raw: str) -> list[str]:
    return [item for item in (raw or "").split(",") if item.strip()]


def _read(record: PublishRecord) -> PublishRecordRead:
    warnings: list[str] = []
    if record.detail:
        try:
            warnings = list(json.loads(record.detail).get("warnings") or [])
        except (ValueError, AttributeError):
            warnings = []
    return PublishRecordRead(
        id=record.id,
        article_id=record.article_id,
        url=record.url,
        content_kind=record.content_kind,
        mode=record.mode,
        state=record.state,
        title=record.title,
        warnings=warnings,
        created_at=record.created_at,
    )


@router.get("/publish/csdn", response_model=CsdnConfigRead)
def read_config(session: Session = Depends(get_session)) -> CsdnConfigRead:
    config = load_csdn(session)
    cookie = _cookie(session)
    return CsdnConfigRead(
        configured=bool(cookie),
        username=config.get("csdn_username", ""),
        tags=_tags(config.get("csdn_tags", "")),
        categories=config.get("csdn_categories", ""),
        cookie_hint=cookie_hint(cookie),
    )


@router.put("/publish/csdn", response_model=CsdnConfigRead)
def update_config(
    payload: CsdnConfigUpdate,
    session: Session = Depends(get_session),
) -> CsdnConfigRead:
    values: dict[str, str | None] = {}
    if payload.clear_cookie:
        values["csdn_cookie"] = None
    elif payload.cookie is not None:
        values["csdn_cookie"] = payload.cookie
    if payload.username is not None:
        values["csdn_username"] = payload.username
    if payload.tags is not None:
        values["csdn_tags"] = ",".join(tag.strip() for tag in payload.tags if tag.strip())
    if payload.categories is not None:
        values["csdn_categories"] = payload.categories
    save_csdn(session, values)
    session.commit()
    return read_config(session)


@router.post("/publish/csdn/check", response_model=CsdnCheckRead)
def check_cookie(session: Session = Depends(get_session)) -> CsdnCheckRead:
    cookie = _cookie(session)
    if not cookie:
        raise _error(400, "csdn_not_configured", "还没有保存 CSDN Cookie")
    client = CsdnClient(cookie)
    try:
        articles = client.list_articles(page=1, size=5)
    except CsdnAuthError as error:
        raise _error(400, "csdn_auth", f"Cookie 无效或已过期：{error}") from error
    except CsdnError as error:
        raise _error(502, "csdn_unreachable", str(error)) from error
    finally:
        client.close()
    return CsdnCheckRead(
        ok=True,
        username=load_csdn(session).get("csdn_username", ""),
        recent_titles=[str(item.get("title") or "") for item in articles],
    )


@router.post("/translations/{translation_id}/publish/csdn", response_model=PublishRecordRead)
def publish_translation(
    translation_id: str,
    payload: PublishRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> PublishRecordRead:
    translation = session.get(Translation, translation_id)
    if translation is None:
        raise _error(404, "translation_not_found", "论文不存在")

    cookie = _cookie(session)
    if not cookie:
        raise _error(400, "csdn_not_configured", "先保存 CSDN Cookie 再发布")
    config = load_csdn(session)
    tags = payload.tags if payload.tags is not None else _tags(config.get("csdn_tags", ""))

    try:
        outcome = publish(
            session,
            _settings(request),
            translation,
            cookie=cookie,
            username=config.get("csdn_username", ""),
            content_kind=payload.content,
            mode=payload.mode,
            title=payload.title,
            tags=tags,
            description=payload.description,
            read_type=payload.read_type,
        )
    except PublishError as error:
        raise _error(400, "csdn_publish_failed", str(error)) from error

    session.commit()
    return _read(outcome.record)


@router.get("/translations/{translation_id}/publish", response_model=list[PublishRecordRead])
def list_publishes(
    translation_id: str,
    session: Session = Depends(get_session),
) -> list[PublishRecordRead]:
    records = session.scalars(
        select(PublishRecord)
        .where(PublishRecord.translation_id == translation_id)
        .order_by(PublishRecord.created_at.desc())
    )
    return [_read(record) for record in records]
