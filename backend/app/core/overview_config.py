"""Runtime configuration for paper overview generation.

Follows the ad-hoc environment pattern already used by ``PAPERTRANS_GLOSSARY`` and
the ``_env_flag`` helpers in ``runner.py`` rather than extending the frozen
``Settings`` dataclass, so a missing or malformed variable can never break startup.
"""

import os
from dataclasses import dataclass
from urllib.parse import urlparse

BACKEND_OFF = "off"
BACKEND_API = "api"

DEFAULT_MAX_CHARS = 120_000


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class OverviewSettings:
    backend: str = BACKEND_OFF
    api_base: str = ""
    api_key: str = ""
    model: str = ""
    max_chars: int = DEFAULT_MAX_CHARS
    # Reasoning models can spend the whole output budget on thinking and return an
    # empty message. Guide writing does not need deep reasoning, so ask for less.
    reasoning_effort: str = "low"

    @property
    def enabled(self) -> bool:
        return (
            self.backend == BACKEND_API
            and bool(self.api_base)
            and bool(self.api_key)
            and bool(self.model)
        )

    @property
    def provider_label(self) -> str:
        if not self.api_base:
            return ""
        parsed = urlparse(self.api_base)
        return parsed.netloc or self.api_base

    def missing(self) -> list[str]:
        """Which variables are absent, for an honest UI message."""
        absent = []
        if not self.api_base:
            absent.append("PAPERTRANS_OVERVIEW_API_BASE")
        if not self.api_key:
            absent.append("PAPERTRANS_OVERVIEW_API_KEY")
        if not self.model:
            absent.append("PAPERTRANS_OVERVIEW_MODEL")
        return absent

    @classmethod
    def from_env(cls) -> "OverviewSettings":
        return cls(
            backend=_env("PAPERTRANS_OVERVIEW_BACKEND", BACKEND_OFF).lower(),
            api_base=_env("PAPERTRANS_OVERVIEW_API_BASE").rstrip("/"),
            api_key=_env("PAPERTRANS_OVERVIEW_API_KEY"),
            model=_env("PAPERTRANS_OVERVIEW_MODEL"),
            max_chars=_env_int("PAPERTRANS_OVERVIEW_MAX_CHARS", DEFAULT_MAX_CHARS),
            reasoning_effort=_env("PAPERTRANS_OVERVIEW_REASONING_EFFORT", "low"),
        )
