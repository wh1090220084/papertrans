from dataclasses import dataclass
from typing import Literal

BlockKind = Literal[
    "title",
    "heading",
    "paragraph",
    "caption",
    "reference",
    "figure",
    "table",
    "formula",
]


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    source_text: str | None
    translated_text: str | None
    asset_path: str | None
    page_number: int | None = None
