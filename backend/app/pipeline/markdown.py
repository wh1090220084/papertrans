import re
from functools import lru_cache
from pathlib import PurePosixPath

from app.pipeline.contracts import Block
from app.pipeline.protect import strip_prompt_echo

_DISPLAY_LATEX = re.compile(r"\\\[([\s\S]+?)\\\]")
_INLINE_LATEX = re.compile(r"\\\(([\s\S]+?)\\\)")
_TEXTBF = re.compile(r"\\textbf\s*\{([^{}]*)\}")
_TEXT = re.compile(r"\\text\s*\{([^{}]*)\}")
_TEXTIT = re.compile(r"\\textit\s*\{([^{}]*)\}")
_BOXED = re.compile(r"\\(?:boxed|fbox)\s*\{([^{}]*)\}")
_SECTION = re.compile(r"\\(?:sub)*section\s*\{([^{}]*)\}")
_QUAD = re.compile(r"\\quad\b")
_TABULAR = re.compile(
    r"\\begin\{tabular\}(?:\{[^{}]*\})?([\s\S]*?)\\end\{tabular\}"
)
_TABLE_ENV = re.compile(r"\\(?:begin|end)\{table\*?\}")
_DISPLAY_ENVIRONMENT = re.compile(
    r"\\begin\{([A-Za-z*]+)\}([\s\S]*)\\end\{\1\}"
)
_URL = re.compile(r"https?://[^\s}]+")
_NEW_BLOCK_PREFIX = re.compile(
    r"^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|"
    r"(?:表|图)\s*\d+|Table\s+\d+|Figure\s+\d+)",
    flags=re.IGNORECASE,
)
_TERMINAL_PUNCTUATION = tuple("。！？；.!?;")
_MATH_STYLE_COMMAND = re.compile(
    r"\\(?:dot|ddot|hat|bar|vec|tilde|widehat|widetilde|overline|underline|"
    r"mathbf|mathit|mathcal|mathrm|mathsf|mathtt|text|textrm|rm|bf|it)"
    r"(?![A-Za-z])"
)
_MAX_INLINE_FORMULA_LENGTH = 80
_ADJACENT_PAGE_WINDOW = 12
_FUZZY_COVERAGE = 0.75
_SHORT_FORMULA_LENGTH = 8
_SHORT_FUZZY_COVERAGE = 0.6
_ARRAY_FRAGMENT = re.compile(
    r"\\begin\{array\}\s*\{[^{}]*\}\s*(?P<content>[\s\S]*?)"
    r"\s*\\hline\s*\\end\{array\}"
)
_ARRAY_FRAGMENT_RELATION = re.compile(
    r"=|\\leq|\\geq|\\leqslant|\\geqslant|\\approx|\\propto|\\in(?![A-Za-z])"
)


def _safe_asset_path(asset_path: str) -> str:
    normalized = asset_path.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Unsafe Markdown asset path: {asset_path}")
    return path.as_posix()


def _asset_url(asset_path: str, asset_prefix: str) -> str:
    safe_path = _safe_asset_path(asset_path)
    return f"{asset_prefix.rstrip('/')}/{safe_path}" if asset_prefix else safe_path


def _display_text(block: Block) -> str:
    return (block.translated_text or block.source_text or "").strip()


def _strip_outer_latex(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith(r"\[") and stripped.endswith(r"\]"):
        return stripped[2:-2].strip()
    if stripped.startswith(r"\(") and stripped.endswith(r"\)"):
        return stripped[2:-2].strip()
    return stripped


def normalize_heading_text(text: str) -> str:
    normalized = _strip_outer_latex(strip_prompt_echo(text))
    normalized = _TABLE_ENV.sub("", normalized)
    while _TABULAR.search(normalized):
        normalized = _TABULAR.sub(r"\1", normalized)
    while environment := _DISPLAY_ENVIRONMENT.fullmatch(normalized):
        if environment.group(1) not in {
            "align",
            "align*",
            "equation",
            "equation*",
            "gather",
            "gather*",
        }:
            break
        normalized = environment.group(2).strip()
    while _TEXTBF.search(normalized):
        normalized = _TEXTBF.sub(r"\1", normalized)
    while _TEXTIT.search(normalized):
        normalized = _TEXTIT.sub(r"\1", normalized)
    while _BOXED.search(normalized):
        normalized = _BOXED.sub(r"\1", normalized)
    normalized = _TEXT.sub(r"\1", normalized)
    normalized = _SECTION.sub(r"\1", normalized)
    normalized = _QUAD.sub(" ", normalized)
    normalized = _INLINE_LATEX.sub(r"$\1$", normalized)
    normalized = normalized.replace(r"\\", " ")
    return " ".join(normalized.split())


def _normalize_text(text: str) -> str:
    normalized = _DISPLAY_LATEX.sub(
        lambda match: f"$${match.group(1).strip()}$$",
        strip_prompt_echo(text),
    )
    normalized = _INLINE_LATEX.sub(
        lambda match: f"${match.group(1).strip()}$",
        normalized,
    )
    while _TEXTBF.search(normalized):
        normalized = _TEXTBF.sub(r"**\1**", normalized)
    normalized = _TEXT.sub(r"\1", normalized)
    return _strip_unmatched_closing_braces(normalized).strip()


def _strip_unmatched_closing_braces(text: str) -> str:
    output: list[str] = []
    depth = 0
    in_math = False
    index = 0
    while index < len(text):
        character = text[index]
        if character == "$" and (index == 0 or text[index - 1] != "\\"):
            in_math = not in_math
            output.append(character)
        elif in_math:
            output.append(character)
        elif character == "{":
            depth += 1
            output.append(character)
        elif character == "}":
            if depth:
                depth -= 1
                output.append(character)
        else:
            output.append(character)
        index += 1
    return "".join(output)


def normalize_formula_markdown(
    text: str,
    *,
    equation_number: int | None = None,
) -> str:
    formula = text.strip()
    while True:
        if formula.startswith("$$") and formula.endswith("$$"):
            formula = formula[2:-2].strip()
        elif formula.startswith(r"\[") and formula.endswith(r"\]"):
            formula = formula[2:-2].strip()
        elif formula.startswith(r"\(") and formula.endswith(r"\)"):
            formula = formula[2:-2].strip()
        else:
            break
    environment = _DISPLAY_ENVIRONMENT.fullmatch(formula)
    if environment is not None and environment.group(1) in {
        "align",
        "align*",
        "equation",
        "equation*",
        "gather",
        "gather*",
    }:
        formula = environment.group(2).strip()
    if equation_number is not None and not re.search(r"\\tag\s*\{", formula):
        formula = f"{formula.rstrip()} \\tag{{{equation_number}}}"
    return f"$$\n{formula}\n$$"


def _normalize_formula(text: str) -> str:
    return normalize_formula_markdown(text)


def _is_display_formula(text: str) -> bool:
    stripped = text.strip()
    return (
        stripped.startswith(r"\[")
        and stripped.endswith(r"\]")
    ) or (
        stripped.startswith("$$")
        and stripped.endswith("$$")
    ) or (
        _DISPLAY_ENVIRONMENT.fullmatch(stripped) is not None
    )


def _display_environment(text: str):
    return _DISPLAY_ENVIRONMENT.fullmatch(_strip_outer_latex(text))


def _display_urls(text: str) -> list[str]:
    environment = _display_environment(text)
    if environment is None:
        return []
    return _URL.findall(environment.group(2))


def _text_only_display_content(text: str) -> str | None:
    inner = _strip_outer_latex(text)
    if _DISPLAY_ENVIRONMENT.fullmatch(inner) is not None:
        return None
    match = _TEXT.fullmatch(inner)
    return match.group(1).strip() if match is not None else None


def _is_math_display_block(block: Block) -> bool:
    source_text = (block.source_text or "").strip()
    if not source_text or not _is_display_formula(source_text):
        return False
    return _text_only_display_content(source_text) is None


def _is_equation_fragment(formula_body: str) -> bool:
    """Detect a single row that was cut out of a table-like equation.

    PP-Structure sometimes returns the ``\\begin{array}{c} X \\\\ \\hline
    \\end{array}`` slice of a multi-row equation as its own formula block. Such a
    row carries no relation on its own, so rendering it as a display equation
    only adds a stray symbol followed by a rule.
    """
    match = _ARRAY_FRAGMENT.fullmatch(" ".join(formula_body.split()))
    if match is None:
        return False
    content = match.group("content").rstrip()
    if content.endswith("\\\\"):
        content = content[:-2].rstrip()
    if not content or "\\\\" in content:
        return False
    return _ARRAY_FRAGMENT_RELATION.search(content) is None


def _format_display_block(block: Block) -> str | None:
    source_text = (block.source_text or "").strip()
    translated_text = (block.translated_text or "").strip()
    if not source_text or not _is_display_formula(source_text):
        return None

    urls = _display_urls(source_text)
    if len(urls) >= 2:
        return "\n".join(
            f"{index}. {url}"
            for index, url in enumerate(urls, start=1)
        )

    text_source = (
        translated_text
        if _text_only_display_content(translated_text) is not None
        else source_text
    )
    text_content = _text_only_display_content(text_source)
    if text_content is not None:
        return _normalize_text(text_content)
    return _normalize_formula(source_text)


def _formula_body(block: Block) -> str:
    formula = normalize_formula_markdown(
        (block.source_text or block.translated_text or "").strip()
    )
    if formula.startswith("$$\n") and formula.endswith("\n$$"):
        return formula[3:-3].strip()
    return formula.strip()


@lru_cache(maxsize=8192)
def _canonical_math(text: str) -> str:
    normalized = _INLINE_LATEX.sub(r"\1", text)
    normalized = _DISPLAY_LATEX.sub(r"\1", normalized)
    normalized = normalized.replace("$", "")
    normalized = re.sub(
        r"\^\s*\{\s*\\prime\s*\}",
        "'",
        normalized,
    )
    normalized = normalized.replace("\\prime", "'")
    normalized = re.sub(r"\^\s*'", "'", normalized)
    normalized = re.sub(
        r"\\begin\{array\}\{[^{}]*\}([\s\S]*?)\\end\{array\}",
        r"\1",
        normalized,
    )
    normalized = re.sub(
        r"\\(?:dots|ldots|cdots)(?![A-Za-z])",
        "...",
        normalized,
    )
    normalized = re.sub(
        r"\\(?:,|;|:|!|quad|qquad)",
        "",
        normalized,
    )
    normalized = re.sub(
        r"\\(?:left|right)(?![A-Za-z])",
        "",
        normalized,
    )
    normalized = _MATH_STYLE_COMMAND.sub("", normalized)
    normalized = re.sub(r"\\tag\s*\{[^{}]*\}", "", normalized)
    normalized = normalized.replace("\\", "")
    normalized = normalized.replace("{", "").replace("}", "")
    normalized = re.sub(r"\s+", "", normalized)
    if normalized.startswith("(") and normalized.endswith(")"):
        normalized = normalized[1:-1]
    return normalized


def _chunk_coverage(needle: str, haystack: str, size: int = 4) -> float:
    """Return the fraction of ``needle`` character windows present in ``haystack``."""
    if len(needle) < size or len(haystack) < size:
        return 0.0
    windows = [
        needle[offset : offset + size]
        for offset in range(len(needle) - size + 1)
    ]
    found = sum(1 for window in windows if window in haystack)
    return found / len(windows)


def _appears_in_text(formula: str, text: str) -> bool:
    if formula in text:
        return True
    threshold = (
        _FUZZY_COVERAGE
        if len(formula) > _SHORT_FORMULA_LENGTH
        else _SHORT_FUZZY_COVERAGE
    )
    return _chunk_coverage(formula, text) >= threshold


def _neighbor_is_searchable(
    neighbor: Block,
    page_number: int | None,
    neighbor_index: int,
    index: int,
) -> bool:
    if neighbor.kind in {"formula", "figure", "table"}:
        return False
    if page_number is None or neighbor.page_number is None:
        return True
    if neighbor.page_number == page_number:
        return True
    return (
        abs(neighbor.page_number - page_number) == 1
        and abs(neighbor_index - index) <= _ADJACENT_PAGE_WINDOW
    )


def _is_duplicate_inline_formula(
    blocks: list[Block],
    index: int,
    formula_body: str,
) -> bool:
    if re.search(r"\\tag\s*\{", formula_body):
        return False
    formula_parts = re.split(
        r"\\,(?=\\lambda)|,\s*(?=\\lambda)",
        formula_body,
    )
    canonical_parts = [
        re.sub(r"[.,;:]+$", "", _canonical_math(part))
        for part in formula_parts
    ]
    canonical_parts = [part for part in canonical_parts if part]
    if not canonical_parts or any(
        len(part) > _MAX_INLINE_FORMULA_LENGTH for part in canonical_parts
    ):
        return False
    page_number = blocks[index].page_number
    if page_number is None:
        neighbor_indices = range(
            max(0, index - 8),
            min(len(blocks), index + 9),
        )
    else:
        neighbor_indices = range(len(blocks))
    for neighbor_index in neighbor_indices:
        if neighbor_index == index:
            continue
        neighbor = blocks[neighbor_index]
        if not _neighbor_is_searchable(neighbor, page_number, neighbor_index, index):
            continue
        neighbor_text = neighbor.translated_text or neighbor.source_text or ""
        if not neighbor_text:
            continue
        canonical_neighbor = _canonical_math(neighbor_text)
        if all(
            _appears_in_text(part, canonical_neighbor)
            for part in canonical_parts
        ):
            return True
    return False


def _looks_like_sentence(text: str) -> bool:
    return text.endswith(("。", "！", "？", "；", ".", "!", "?", ";"))


def join_continuation_text(left: str, right: str) -> str:
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left
    if left.endswith(("-", "‐", "‑")):
        if right[0].islower():
            return left[:-1] + right
        return left + right
    if left.endswith(("—", "–")):
        first = right[0]
        if first.islower() or "\u4e00" <= first <= "\u9fff":
            return left.rstrip("—–") + right
        return left + right
    left_character = left[-1]
    right_character = right[0]
    if "\u4e00" <= left_character <= "\u9fff":
        return left + right
    if "\u4e00" <= right_character <= "\u9fff":
        return left + right
    if right_character in ",.;:!?，。；：！？":
        return left + right
    return f"{left} {right}"


def _has_continuation_boundary(
    previous_text: str,
    current_text: str,
    *,
    same_page: bool = False,
) -> bool:
    left = previous_text.rstrip()
    right = current_text.lstrip()
    if not left or not right:
        return False
    if left.endswith(("-", "‐", "‑", "—", "–")):
        return True
    left_character = left[-1]
    right_character = right[0]
    if left_character in ",:;" and (
        right_character.islower() or "\u4e00" <= right_character <= "\u9fff"
    ):
        return True
    if left_character.islower() and right_character.islower():
        return True
    if same_page:
        # Two Chinese paragraphs on one page are separate blocks: with no
        # lowercase signal and no terminal or continuation mark, gluing them
        # joins an author line or a list lead-in onto the next paragraph.
        return False
    return (
        "\u4e00" <= left_character <= "\u9fff"
        and "\u4e00" <= right_character <= "\u9fff"
    )


def should_merge_continuation(previous: Block, current: Block) -> bool:
    if previous.kind != "paragraph":
        return False
    if current.kind != "paragraph":
        return False
    if previous.page_number is None or current.page_number is None:
        return False
    if current.page_number not in {
        previous.page_number,
        previous.page_number + 1,
    }:
        return False
    previous_text = (previous.translated_text or previous.source_text or "").strip()
    current_text = (current.translated_text or current.source_text or "").strip()
    if not previous_text or not current_text:
        return False
    if previous_text.endswith(_TERMINAL_PUNCTUATION):
        return False
    if _NEW_BLOCK_PREFIX.match(current_text):
        return False
    return _has_continuation_boundary(
        previous_text,
        current_text,
        same_page=previous.page_number == current.page_number,
    )


def _merge_page_continuations(blocks: list[Block]) -> list[Block]:
    merged: list[Block] = []
    for block in blocks:
        merge_index: int | None = None
        for index in range(len(merged) - 1, -1, -1):
            candidate = merged[index]
            if candidate.kind in {"title", "heading"}:
                break
            if should_merge_continuation(candidate, block):
                merge_index = index
                break
            if candidate.kind not in {"paragraph", "reference"}:
                # A formula, figure or table sits between the two paragraphs,
                # so the sentence was split around it: merging would move the
                # paragraph past the visual and leave the equation behind.
                break
        if merge_index is not None:
            previous = merged[merge_index]
            merged[merge_index] = Block(
                kind=previous.kind,
                source_text=join_continuation_text(
                    previous.source_text or "",
                    block.source_text or "",
                ),
                translated_text=join_continuation_text(
                    previous.translated_text or "",
                    block.translated_text or "",
                ),
                asset_path=previous.asset_path,
                page_number=previous.page_number,
            )
            continue
        merged.append(block)
    return merged


def assemble_markdown(title: str, blocks: list[Block], asset_prefix: str) -> str:
    blocks = _merge_page_continuations(blocks)
    sections: list[str] = [f"# {normalize_heading_text(title)}"]

    for block_index, block in enumerate(blocks):
        if block.kind == "title":
            continue
        if block.kind == "heading":
            text = normalize_heading_text(_display_text(block))
            if text:
                sections.append(text if _looks_like_sentence(text) else f"## {text}")
            continue
        if block.kind == "formula":
            formula = (block.source_text or block.translated_text or "").strip()
            if formula:
                formula_body = _formula_body(block)
                if _is_equation_fragment(formula_body):
                    continue
                if _is_duplicate_inline_formula(
                    blocks,
                    block_index,
                    formula_body,
                ):
                    continue
                sections.append(
                    _format_display_block(block) or _normalize_formula(formula)
                )
            continue
        display_block = _format_display_block(block)
        if display_block is not None:
            if (
                _is_math_display_block(block)
                and _is_duplicate_inline_formula(
                    blocks,
                    block_index,
                    _formula_body(block),
                )
            ):
                continue
            sections.append(display_block)
            continue
        if block.kind in {"figure", "table"}:
            if block.asset_path is None:
                continue
            label = "Figure" if block.kind == "figure" else "Table"
            sections.append(f"![{label}]({_asset_url(block.asset_path, asset_prefix)})")
            continue

        text = _normalize_text(_display_text(block))
        if text:
            sections.append(f"*{text}*" if block.kind == "caption" else text)

    return "\n\n".join(sections).rstrip() + "\n"
