from datetime import datetime

from pydantic import BaseModel


class OverviewCreate(BaseModel):
    force: bool = False


class OverviewSectionRead(BaseModel):
    order_index: int
    heading: str
    role: str
    page_start: int | None = None
    page_end: int | None = None
    target_chars: int = 0
    content_md: str | None = None
    quote: str | None = None
    status: str = "pending"
    error_message: str | None = None


class OverviewRead(BaseModel):
    translation_id: str
    status: str
    backend: str
    model: str
    prompt_version: int
    headline: str | None = None
    authors: str | None = None
    venue: str | None = None
    narrative_md: str | None = None
    spoken_short: str | None = None
    spoken_long: str | None = None
    degraded: bool = False
    error_message: str | None = None
    call_count: int = 0
    created_at: datetime | None = None
    completed_at: datetime | None = None
    sections: list[OverviewSectionRead] = []


class OverviewConfigRead(BaseModel):
    enabled: bool
    backend: str
    provider_label: str
    model: str
    missing: list[str]
    api_base: str = ""
    api_key_set: bool = False
    api_key_hint: str = ""
    reasoning_effort: str = ""
    source: str = "env"


class ModelApiConfigUpdate(BaseModel):
    api_base: str = ""
    api_key: str = ""
    clear_api_key: bool = False
    model: str = ""
    reasoning_effort: str = "low"
    max_chars: int | None = None


class ModelApiTestPayload(BaseModel):
    api_base: str = ""
    api_key: str = ""
    model: str = ""


class ModelApiTestResult(BaseModel):
    ok: bool
    message: str
    latency_ms: int = 0
    model: str = ""
    preview: str = ""


class ModelListRead(BaseModel):
    models: list[str] = []


class OverviewPlanSection(BaseModel):
    order_index: int
    heading: str
    role: str
    target_chars: int
    page_start: int | None = None
    page_end: int | None = None


class OverviewPlan(BaseModel):
    translation_id: str
    status: str
    call_count: int
    body_chars: int
    target_chars: int
    sections: list[OverviewPlanSection]
