"""Runtime setting storage for the model API, saved from the settings page.

Precedence is per field: a non-empty row in ``app_settings`` wins, otherwise the
environment value applies. That lets a deployment keep working from environment
variables while the UI can still override any single field, and clearing a field in
the UI falls back to whatever the environment says instead of silently disabling the
feature.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.overview_config import (
    BACKEND_API,
    BACKEND_OFF,
    DEFAULT_MAX_CHARS,
    OverviewSettings,
)
from app.models import AppSetting

SETTING_KEYS = ("backend", "api_base", "api_key", "model", "reasoning_effort", "max_chars")


def load_overrides(session: Session) -> dict[str, str]:
    rows = session.scalars(select(AppSetting))
    return {row.key: row.value for row in rows if row.key in SETTING_KEYS and row.value}


def save_overrides(session: Session, values: dict[str, str | None]) -> None:
    """``None`` or an empty string removes the override for that field."""
    for key, value in values.items():
        if key not in SETTING_KEYS:
            continue
        row = session.get(AppSetting, key)
        cleaned = (value or "").strip()
        if not cleaned:
            if row is not None:
                session.delete(row)
            continue
        if row is None:
            session.add(AppSetting(key=key, value=cleaned))
        else:
            row.value = cleaned
    session.flush()


def _pick(overrides: dict[str, str], name: str, fallback: str) -> str:
    value = overrides.get(name, "")
    return value if value else fallback


def effective_settings(session: Session, env: OverviewSettings) -> OverviewSettings:
    overrides = load_overrides(session)
    max_chars_raw = overrides.get("max_chars", "")
    try:
        max_chars = int(max_chars_raw) if max_chars_raw else env.max_chars
    except ValueError:
        max_chars = env.max_chars
    return OverviewSettings(
        backend=_pick(overrides, "backend", env.backend),
        api_base=_pick(overrides, "api_base", env.api_base).rstrip("/"),
        api_key=_pick(overrides, "api_key", env.api_key),
        model=_pick(overrides, "model", env.model),
        max_chars=max_chars or DEFAULT_MAX_CHARS,
        reasoning_effort=_pick(overrides, "reasoning_effort", env.reasoning_effort),
    )


def backend_for(settings: OverviewSettings) -> str:
    """A saved configuration is either complete enough to use, or off.

    Computed from the fields alone: ``OverviewSettings.enabled`` itself consults
    ``backend``, so deriving the flag from it would be circular.
    """
    complete = bool(settings.api_base and settings.api_key and settings.model)
    return BACKEND_API if complete else BACKEND_OFF
