from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid4())


class Node(Base):
    __tablename__ = "nodes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    translations: Mapped[list["Translation"]] = relationship(back_populates="node")


class Translation(Base):
    __tablename__ = "translations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    title: Mapped[str] = mapped_column(String(500), default="待解析论文")
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    source_value: Mapped[str] = mapped_column(Text, nullable=False)
    source_pdf_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_language_code: Mapped[str] = mapped_column(String(20), nullable=False)
    target_language_name_zh: Mapped[str] = mapped_column(String(80), nullable=False)
    target_language_name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    node_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("nodes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    auto_overview: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    node: Mapped[Node | None] = relationship(back_populates="translations")
    blocks: Mapped[list["TranslationBlock"]] = relationship(
        back_populates="translation",
        cascade="all, delete-orphan",
    )


class TranslationBlock(Base):
    __tablename__ = "translation_blocks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    translation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("translations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    reading_order: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    translated_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    asset_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    bounding_box_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    translation: Mapped[Translation] = relationship(back_populates="blocks")


class AppSetting(Base):
    """Runtime-editable settings saved from the UI.

    Environment variables stay as defaults; a non-empty row here overrides one field.
    Clear a row and the environment value applies again.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )


class PaperOverview(Base):
    """A reading guide for one translated paper.

    Deliberately separate from ``Translation``: a failed guide must never touch the
    translation's status, and a translation is readable long before a guide exists.
    """

    __tablename__ = "paper_overviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    translation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("translations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    backend: Mapped[str] = mapped_column(String(20), default="api")
    model: Mapped[str] = mapped_column(String(120), default="")
    prompt_version: Mapped[int] = mapped_column(Integer, default=1)
    source_hash: Mapped[str] = mapped_column(String(64), default="")
    output_language_code: Mapped[str] = mapped_column(String(20), default="")
    headline: Mapped[str | None] = mapped_column(String(300), nullable=True)
    authors: Mapped[str | None] = mapped_column(String(500), nullable=True)
    venue: Mapped[str | None] = mapped_column(String(300), nullable=True)
    narrative_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    spoken_short: Mapped[str | None] = mapped_column(Text, nullable=True)
    spoken_long: Mapped[str | None] = mapped_column(Text, nullable=True)
    degraded: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sections: Mapped[list["OverviewSection"]] = relationship(
        back_populates="overview",
        cascade="all, delete-orphan",
        order_by="OverviewSection.order_index",
    )


class OverviewSection(Base):
    """One durable unit of guide generation, mirroring ``TranslationBlock``."""

    __tablename__ = "overview_sections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    overview_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("paper_overviews.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str] = mapped_column(String(500), nullable=False)
    role: Mapped[str] = mapped_column(String(30), default="unknown")
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_hash: Mapped[str] = mapped_column(String(64), default="")
    target_chars: Mapped[int] = mapped_column(Integer, default=0)
    content_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )

    overview: Mapped[PaperOverview] = relationship(back_populates="sections")


class PublishRecord(Base):
    """One attempt to push a paper to an external blog.

    Kept because CSDN's save endpoint answers 200 for several kinds of silent
    failure, and because re-publishing should update the existing article
    instead of creating a second copy: ``article_id`` is the key that makes the
    second publish an update.
    """

    __tablename__ = "publish_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    translation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("translations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(20), default="csdn", nullable=False)
    article_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_kind: Mapped[str] = mapped_column(String(20), default="translated", nullable=False)
    mode: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    state: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    title: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )
