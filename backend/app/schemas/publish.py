from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CsdnConfigRead(BaseModel):
    configured: bool
    username: str = ""
    tags: list[str] = Field(default_factory=list)
    categories: str = ""
    cookie_hint: str = ""


class CsdnConfigUpdate(BaseModel):
    cookie: str | None = None
    clear_cookie: bool = False
    username: str | None = None
    tags: list[str] | None = None
    categories: str | None = None


class CsdnCheckRead(BaseModel):
    ok: bool
    username: str = ""
    recent_titles: list[str] = Field(default_factory=list)


class PublishRequest(BaseModel):
    content: Literal["translated", "overview"] = "translated"
    mode: Literal["draft", "publish"] = "draft"
    title: str | None = None
    tags: list[str] | None = None
    description: str | None = None
    read_type: Literal["public", "private"] = "public"


class PublishRecordRead(BaseModel):
    id: str
    article_id: str
    url: str
    content_kind: str
    mode: str
    state: str
    title: str
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime
