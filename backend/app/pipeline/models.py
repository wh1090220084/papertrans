from dataclasses import dataclass
from pathlib import Path
from typing import Literal

LayoutKind = Literal[
    "title",
    "heading",
    "text",
    "caption",
    "reference",
    "figure",
    "table",
    "formula",
]


class LocalModelError(RuntimeError):
    """A model directory is missing or unreadable — repeating the run cannot help."""

    retryable = False


@dataclass(frozen=True)
class RenderedPage:
    page_number: int
    image_path: Path
    width: int
    height: int
    text: str


@dataclass(frozen=True)
class LayoutRegion:
    kind: LayoutKind
    bbox: tuple[float, float, float, float]
    confidence: float
    text: str | None = None
    crop_bbox: tuple[float, float, float, float] | None = None
    crop_mask_bboxes: tuple[tuple[float, float, float, float], ...] = ()
