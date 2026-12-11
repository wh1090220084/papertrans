"""Push a translated paper (or its reading guide) to CSDN.

Two rules shape this service:

* A publish is only reported as successful after the article is read back. The
  save endpoint answers 200 for at least three kinds of silent failure, so the
  id alone proves nothing.
* Re-publishing the same paper updates the article it created last time instead
  of adding a second copy. The lookup key is the most recent record with a live
  ``article_id``.

Images are deliberately not uploaded yet. CSDN rejects external image URLs and
resolves relative paths to nothing, so a published draft will show broken images
until the upload channel is verified against a real account; the response says
so rather than pretending the article is complete.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import PublishRecord, Translation
from app.services.csdn_client import (
    CsdnAuthError,
    CsdnClient,
    CsdnError,
    CsdnRateLimited,
    build_payload,
)
from app.services.csdn_format import (
    ArticleError,
    check_math_fidelity,
    prepare_article,
    replace_images,
)
from app.services.csdn_math import KatexRenderer

CONTENT_FILES = {
    "translated": ("translated.md", "译文"),
    "overview": ("overview.md", "导读"),
}
STATE_BY_CSDN_STATUS = {0: "published", 1: "published", 2: "draft", 6: "rejected", 16: "reviewing"}


class PublishError(RuntimeError):
    """Anything that stops the article before or during the request."""


@dataclass(frozen=True)
class PublishOutcome:
    record: PublishRecord
    warnings: list[str]


def transfer_images(
    api: CsdnClient, root: Path, refs: list[str]
) -> tuple[dict[str, str], list[str]]:
    """Upload local images to CSDN's own image host.

    External URLs and relative paths both fail on the reading page (one is
    blocked by the referer check, the other does not resolve), so every image
    has to live on ``i-blog.csdnimg.cn`` before the article is sent.
    """

    def upload(ref: str) -> tuple[str, str | None]:
        if ref.startswith(("http://", "https://", "data:")):
            return ref, ref
        local = root / ref
        if not local.exists():
            return ref, None
        try:
            url = api.upload_image(local.read_bytes(), local.suffix.lstrip(".") or "png")
        except CsdnError:
            return ref, None
        return ref, url

    mapping: dict[str, str] = {}
    failed: list[str] = []
    # Four at a time: the images are a few hundred KB each and the storage host
    # is the bottleneck, not the CPU.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for ref, url in pool.map(upload, refs):
            if url:
                mapping[ref] = url
            else:
                failed.append(ref)
    return mapping, failed


def paper_dir(settings: Settings, translation_id: str) -> Path:
    return settings.data_dir / "papers" / translation_id


def previous_article_id(session: Session, translation_id: str) -> str:
    record = session.scalars(
        select(PublishRecord)
        .where(
            PublishRecord.translation_id == translation_id,
            PublishRecord.platform == "csdn",
            PublishRecord.article_id != "",
        )
        .order_by(PublishRecord.created_at.desc())
    ).first()
    return record.article_id if record else ""


def _source_url(translation: Translation) -> str:
    value = (translation.source_value or "").strip()
    return value if value.startswith(("http://", "https://")) else ""


def publish(
    session: Session,
    settings: Settings,
    translation: Translation,
    *,
    cookie: str,
    username: str = "",
    content_kind: str = "translated",
    mode: str = "draft",
    title: str | None = None,
    tags: list[str] | None = None,
    description: str | None = None,
    read_type: str = "public",
    upload_images: bool = True,
    client: CsdnClient | None = None,
) -> PublishOutcome:
    if content_kind not in CONTENT_FILES:
        raise PublishError(f"不认识的内容类型：{content_kind}")
    if mode not in {"draft", "publish"}:
        raise PublishError(f"不认识的发布方式：{mode}")
    if mode == "publish" and read_type == "public" and not tags:
        raise PublishError("公开发布必须有标签，CSDN 会直接拒绝")

    filename, label = CONTENT_FILES[content_kind]
    path = paper_dir(settings, translation.id) / filename
    if not path.exists():
        raise PublishError(f"这篇还没有{label}，先生成再发布")

    renderer = KatexRenderer(settings.project_root)
    try:
        article = prepare_article(
            path.read_text(encoding="utf-8"),
            title=title,
            tags=tags or [],
            description=description,
            source_url=_source_url(translation),
            math_renderer=renderer.render if renderer.available else None,
        )
    except ArticleError as error:
        raise PublishError(str(error)) from error

    problems = check_math_fidelity(article.markdown, article.html)
    if problems:
        raise PublishError("公式未能原样保留：" + "；".join(problems[:3]))

    warnings: list[str] = list(article.warnings)
    if not renderer.available:
        warnings.append("没有找到 Node 或 KaTeX，公式会以 $...$ 原文显示")

    article_id = previous_article_id(session, translation.id)
    owns_client = client is None
    api = client or CsdnClient(cookie)
    try:
        if article.images:
            if upload_images and hasattr(api, "upload_image"):
                mapping, failed = transfer_images(api, path.parent, article.images)
                if mapping:
                    # Swapping the URLs changes the HTML too, so the document is
                    # rebuilt rather than patched in place.
                    article = prepare_article(
                        replace_images(article.markdown, mapping),
                        title=article.title,
                        tags=article.tags,
                        description=article.description,
                        append_footer=False,
                        math_renderer=renderer.render if renderer.available else None,
                    )
                    warnings.extend(article.warnings)
                warnings.append(f"图片：{len(mapping)} 张已转存到 CSDN 图床")
                if failed:
                    warnings.append(f"{len(failed)} 张上传失败，线上仍是本地路径")
            else:
                warnings.append(
                    f"正文引用了 {len(article.images)} 张本地图片，未上传，线上会显示裂图"
                )

        payload = build_payload(
            title=article.title,
            markdown=article.markdown,
            html=article.html,
            tags=article.tags,
            description=article.description,
            article_id=article_id,
            publish=mode == "publish",
            read_type=read_type,
        )
        result = api.save_article(payload)
        detail = api.get_article(result.article_id)
    except CsdnAuthError as error:
        raise PublishError(f"CSDN 登录态失效，重新复制 Cookie：{error}") from error
    except CsdnRateLimited as error:
        raise PublishError(f"CSDN 限流，大约十分钟后再试：{error}") from error
    except CsdnError as error:
        raise PublishError(str(error)) from error
    finally:
        if owns_client:
            api.close()

    state = STATE_BY_CSDN_STATUS.get(detail.get("status"), "unknown")
    url = result.url or (api.article_url(username, result.article_id) if username else "")

    record = PublishRecord(
        translation_id=translation.id,
        platform="csdn",
        article_id=result.article_id,
        url=url,
        content_kind=content_kind,
        mode=mode,
        state=state,
        title=article.title,
        detail=json.dumps(
            {
                "warnings": warnings,
                "description_chars": len(article.description),
                "markdown_chars": len(article.markdown),
                "images": len(article.images),
            },
            ensure_ascii=False,
        ),
    )
    session.add(record)
    session.flush()
    return PublishOutcome(record=record, warnings=warnings)
