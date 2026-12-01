import re
import secrets
from dataclasses import dataclass


@dataclass(frozen=True)
class ProtectedSpan:
    kind: str
    original: str
    placeholder: str


@dataclass(frozen=True)
class ProtectedText:
    text: str
    spans: list[ProtectedSpan]

    @property
    def placeholder_count(self) -> int:
        return len(self.spans)


_PROTECTED_PATTERN = re.compile(
    r"(?P<display_latex>\\\[[\s\S]+?\\\])"
    r"|(?P<inline_latex>\\\([\s\S]+?\\\))"
    r"|(?P<display>\$\$[\s\S]+?\$\$)"
    r"|(?P<inline>(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$))"
    r"|(?P<code>`+[^`\n]+?`+)"
    r"|(?P<doi>\b10\.\d{4,9}/[^\s<>]+)"
    r"|(?P<citation>\[\d+(?:\s*[-,;]\s*\d+)*\])"
    r"|(?P<url>https?://[^\s<>]+)",
    flags=re.IGNORECASE,
)


def protect_spans(text: str) -> ProtectedText:
    nonce = secrets.token_hex(8)
    while f"[[PT_{nonce}_" in text:
        nonce = secrets.token_hex(8)

    spans: list[ProtectedSpan] = []

    def replace(match: re.Match[str]) -> str:
        kind = match.lastgroup or "span"
        placeholder = f"[[PT_{nonce}_{len(spans):04d}]]"
        spans.append(ProtectedSpan(kind=kind, original=match.group(0), placeholder=placeholder))
        return placeholder

    return ProtectedText(text=_PROTECTED_PATTERN.sub(replace, text), spans=spans)


def restore_spans(text: str, protected: ProtectedText) -> str:
    restored = text
    for span in protected.spans:
        count = restored.count(span.placeholder)
        if count != 1:
            raise ValueError(f"Protected placeholder {span.placeholder} occurred {count} times")
        restored = restored.replace(span.placeholder, span.original)
    return restored
