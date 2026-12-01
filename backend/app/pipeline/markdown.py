import re
from pathlib import PurePosixPath

from app.pipeline.contracts import Block

_DISPLAY_LATEX = re.compile(r"\\\[([\s\S]+?)\\\]")
_INLINE_LATEX = re.compile(r"\\\(([\s\S]+?)\\\)")
_TEXTBF = re.compile(r"\\textbf\s*\{([^{}]*)\}")
_TEXT = re.compile(r"\\text\s*\{([^{}]*)\}")
_TEXTIT = re.compile(r"\\textit\s*\{([^{}]*)\}")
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
    normalized = _strip_outer_latex(text)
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
    normalized = _TEXT.sub(r"\1", normalized)
    normalized = _SECTION.sub(r"\1", normalized)
    normalized = _QUAD.sub(" ", normalized)
    normalized = _INLINE_LATEX.sub(r"$\1$", normalized)
    normalized = normalized.replace(r"\\", " ")
    return " ".join(normalized.split())


def _normalize_text(text: str) -> str:
    normalized = _DISPLAY_LATEX.sub(
        lambda match: f"$${match.group(1).strip()}$$",
        text,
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


def _canonical_math(text: str) -> str:
    normalized = _INLINE_LATEX.sub(r"\1", text)
    normalized = _DISPLAY_LATEX.sub(r"\1", normalized)
    normalized = normalized.replace("$", "")
    normalized = re.sub(
        r"\\begin\{array\}\{[^{}]*\}([\s\S]*?)\\end\{array\}",
        r"\1",
        normalized,
    )
    normalized = re.sub(
        r"\\(?:left|right|,|;|!|quad|qquad|mathrm|rm|text)(?![A-Za-z])",
        "",
        normalized,
    )
    normalized = normalized.replace("\\", "")
    normalized = normalized.replace("{", "").replace("}", "")
    normalized = re.sub(r"\s+", "", normalized)
    if normalized.startswith("(") and normalized.endswith(")"):
        normalized = normalized[1:-1]
    return normalized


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
    if not canonical_parts or any(len(part) > 80 for part in canonical_parts):
        return False
    start = max(0, index - 8)
    end = min(len(blocks), index + 9)
    for neighbor_index in range(start, end):
        if neighbor_index == index:
            continue
        neighbor = blocks[neighbor_index]
        if neighbor.kind in {"formula", "figure", "table"}:
            continue
        neighbor_text = neighbor.translated_text or neighbor.source_text or ""
        canonical_neighbor = _canonical_math(neighbor_text)
        if all(part in canonical_neighbor for part in canonical_parts):
            return True
    return False


def _looks_like_sentence(text: str) -> bool:
    return text.endswith(("。", "！", "？", "；", ".", "!", "?", ";"))


def _join_page_text(left: str, right: str) -> str:
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left
    if left.endswith(("-", "‐", "‑")):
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


def _should_merge_page_continuation(previous: Block, current: Block) -> bool:
    if previous.kind not in {"paragraph", "reference"}:
        return False
    if current.kind not in {"paragraph", "reference"}:
        return False
    if previous.page_number is None or current.page_number is None:
        return False
    if current.page_number != previous.page_number + 1:
        return False
    previous_text = (previous.translated_text or previous.source_text or "").strip()
    current_text = (current.translated_text or current.source_text or "").strip()
    if not previous_text or not current_text:
        return False
    if previous_text.endswith(_TERMINAL_PUNCTUATION):
        return False
    if _NEW_BLOCK_PREFIX.match(current_text):
        return False
    return True


def _merge_page_continuations(blocks: list[Block]) -> list[Block]:
    merged: list[Block] = []
    for block in blocks:
        if merged and _should_merge_page_continuation(merged[-1], block):
            previous = merged[-1]
            merged[-1] = Block(
                kind=previous.kind,
                source_text=_join_page_text(
                    previous.source_text or "",
                    block.source_text or "",
                ),
                translated_text=_join_page_text(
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
