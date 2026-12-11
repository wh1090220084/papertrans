"""CSDN account settings saved from the publish dialog.

Same precedence as the model API settings: a row in ``app_settings`` wins, an
empty value falls back to the environment. The cookie is stored locally in
``data/papertrans.db`` and never returned to the browser in full.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting

CSDN_KEYS = ("csdn_cookie", "csdn_username", "csdn_tags", "csdn_categories")


def load_csdn(session: Session) -> dict[str, str]:
    rows = session.scalars(select(AppSetting).where(AppSetting.key.in_(CSDN_KEYS)))
    return {row.key: row.value for row in rows if row.value}


def save_csdn(session: Session, values: dict[str, str | None]) -> None:
    """``None`` or an empty string removes that field."""
    for key, value in values.items():
        if key not in CSDN_KEYS:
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


def cookie_hint(cookie: str) -> str:
    """What the UI is allowed to know about a stored cookie."""
    return f"已保存（{len(cookie)} 字符）" if cookie else ""
