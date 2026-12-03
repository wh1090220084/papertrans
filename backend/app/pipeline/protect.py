import re
import secrets
from dataclasses import dataclass

from app.pipeline.glossary import Glossary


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


class PlaceholderError(ValueError):
    pass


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
_TEXT_ONLY_DISPLAY_LATEX = re.compile(
    r"\\\[\s*\\text\s*\{([^{}]*)\}\s*\\\]"
)
_TEXT_ONLY_DISPLAY_DOLLARS = re.compile(
    r"\$\$\s*\\text\s*\{([^{}]*)\}\s*\$\$"
)
_PROMPT_ECHO = re.compile(
    r"\s*必须原样保留所有\s*[\[【]{1,2}\s*PT_\.\.\.\s*[\]】]{1,2}\s*占位标记，"
    r"\s*(?:不要|不得|不能|请勿)删除、改写、翻译或调整顺序。?\s*"
)


def unwrap_text_only_latex(text: str) -> str:
    unwrapped = _TEXT_ONLY_DISPLAY_LATEX.sub(r"\1", text)
    return _TEXT_ONLY_DISPLAY_DOLLARS.sub(r"\1", unwrapped)


def strip_prompt_echo(text: str) -> str:
    return _PROMPT_ECHO.sub("", text).strip()


def protect_spans(
    text: str,
    *,
    glossary: Glossary | None = None,
    language_code: str | None = None,
) -> ProtectedText:
    text = unwrap_text_only_latex(text)
    nonce = secrets.token_hex(8)
    while f"[[PT_{nonce}_" in text:
        nonce = secrets.token_hex(8)

    spans: list[ProtectedSpan] = []

    def replace(match: re.Match[str]) -> str:
        kind = match.lastgroup or "span"
        placeholder = f"[[PT_{nonce}_{len(spans):04d}]]"
        spans.append(ProtectedSpan(kind=kind, original=match.group(0), placeholder=placeholder))
        return placeholder

    protected = _PROTECTED_PATTERN.sub(replace, text)
    if glossary is not None and language_code:
        # Terms are locked after formulas and URLs so a word inside a formula
        # or a link is never treated as prose.
        def term_placeholder(translation: str) -> str:
            placeholder = f"[[PT_{nonce}_{len(spans):04d}]]"
            spans.append(
                ProtectedSpan(kind="term", original=translation, placeholder=placeholder)
            )
            return placeholder

        protected = glossary.substitute(protected, language_code, term_placeholder)
    return ProtectedText(text=protected, spans=spans)


def restore_spans(text: str, protected: ProtectedText) -> str:
    restored = text
    for span in protected.spans:
        count = restored.count(span.placeholder)
        if count == 0:
            variant = _placeholder_variant_pattern(span.placeholder)
            matches = variant.findall(restored)
            if len(matches) == 1:
                restored = variant.sub(span.original, restored, count=1)
                continue
            count = len(matches)
        if count != 1:
            raise PlaceholderError(
                f"Protected placeholder {span.placeholder} occurred {count} times"
            )
        restored = _restore_span(restored, span)
    return restored


_CJK_RANGE = r"\u3400-\u4dbf\u4e00-\u9fff"


def _restore_span(text: str, span: ProtectedSpan) -> str:
    placeholder = span.placeholder
    if span.kind != "term":
        return text.replace(placeholder, span.original)
    # The model treats a locked term as a foreign token and pads it with
    # spaces: "4.1 [[PT_x_0000]] 流水线". Chinese takes no space next to another
    # Chinese character, so drop the padding on either side before writing the
    # term back.
    restored = re.sub(
        rf"(?<=[{_CJK_RANGE}])[ \t]*{re.escape(placeholder)}[ \t]*(?=[{_CJK_RANGE}])",
        span.original,
        text,
    )
    if placeholder in restored:
        restored = re.sub(
            rf"(?<=[{_CJK_RANGE}])[ \t]*{re.escape(placeholder)}",
            span.original,
            restored,
        )
    if placeholder in restored:
        restored = re.sub(
            rf"{re.escape(placeholder)}[ \t]*(?=[{_CJK_RANGE}])",
            span.original,
            restored,
        )
    if placeholder in restored:
        restored = restored.replace(placeholder, span.original)
    return restored


def _placeholder_variant_pattern(placeholder: str) -> re.Pattern[str]:
    match = re.fullmatch(r"\[\[PT_([0-9a-f]+)_(\d{4})\]\]", placeholder)
    if match is None:
        return re.compile(re.escape(placeholder))
    nonce, index = match.groups()
    return re.compile(
        rf"[\[【]\s*[\[【]?\s*PT\s*_\s*{nonce}\s*_\s*{index}"
        rf"\s*[\]】]\s*[\]】]?"
    )
