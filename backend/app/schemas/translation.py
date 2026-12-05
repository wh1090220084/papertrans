from datetime import datetime
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


class TranslationCreate(BaseModel):
    source_kind: Literal["url", "local_path"]
    source_value: str = Field(min_length=1, max_length=4096)
    target_language_code: str = Field(min_length=1, max_length=20)
    generate_overview: bool = False

    @field_validator("source_value")
    @classmethod
    def validate_source(cls, value: str, info):
        normalized = value.strip()
        if not normalized:
            raise ValueError("Source cannot be blank")
        if info.data.get("source_kind") == "url":
            parsed = urlparse(normalized)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("Only HTTP and HTTPS paper URLs are supported")
        return normalized


class TranslationNodeUpdate(BaseModel):
    node_id: str | None = None


class TranslationRead(BaseModel):
    id: str
    title: str
    source_kind: str
    source_value: str
    source_pdf_path: str | None
    target_language_code: str
    target_language_name_zh: str
    target_language_name_en: str
    node_id: str | None
    status: str
    progress: int
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    queue_position: int | None = None
    overview_headline: str | None = None
    overview_status: str | None = None


class TranslationQueue(BaseModel):
    """What the worker holds now and what is lined up behind it."""

    active: TranslationRead | None
    waiting: list[TranslationRead]
