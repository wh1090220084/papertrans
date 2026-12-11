"""Turn a translated paper into a CSDN article.

CSDN's ``saveArticle`` takes the Markdown twice: ``markdowncontent`` is stored
verbatim, ``content`` is the HTML the reading page actually shows. CSDN renders
Markdown in its own editor, not on the server, so whatever HTML we send is what
readers see. That makes this module the only place where the two fragile things
can be got wrong:

* ``$x_i^{ins}$`` must reach the page as literal dollars. If Markdown sees the
  underscores first it produces ``<em>`` and the formula is gone.
* ``$`` must not be escaped to ``\\$`` or ``&#36;``; MathJax looks for the
  character, not an entity.

Both are handled the same way: every math span is swapped for an inert token
before Markdown rendering, then written back as HTML-escaped text. CSDN's page
runs MathJax over the text content, which decodes entities back to ``<`` and
``&``, so formulas containing comparisons survive.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Callable

from markdown_it import MarkdownIt

from app.services.csdn_math import repair_tex

MathRenderer = Callable[[list[tuple[str, bool]]], list[str | None]]

CSDN_DESCRIPTION_LIMIT = 256
CSDN_TAG_LIMIT = 5

_MATH_PATTERN = re.compile(
    r"(?P<display>\$\$[\s\S]+?\$\$)"
    r"|(?P<bracket>\\\[[\s\S]+?\\\])"
    r"|(?P<paren>\\\([\s\S]+?\\\))"
    r"|(?P<inline>(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$))"
)
_IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\(\s*([^)\s]+)")
_HTML_IMAGE_PATTERN = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.IGNORECASE)
_HEADING_PATTERN = re.compile(r"^#\s+(.+?)\s*$")
_TAG_CLEANUP = re.compile(r"[#*_`>]+")


class ArticleError(ValueError):
    """The input cannot become a publishable article."""


@dataclass(frozen=True)
class CsdnArticle:
    title: str
    markdown: str
    html: str
    description: str
    tags: list[str]
    images: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    math_total: int = 0
    math_rendered: int = 0


def normalize_math_delimiters(text: str) -> str:
    """Rewrite ``\\[...\\]`` / ``\\(...\\)`` into the dollars CSDN understands."""
    text = re.sub(r"\\\[([\s\S]+?)\\\]", lambda m: f"$${m.group(1)}$$", text)
    return re.sub(r"\\\(([\s\S]+?)\\\)", lambda m: f"${m.group(1)}$", text)


def _protect_math(text: str) -> tuple[str, list[tuple[str, str]]]:
    spans: list[tuple[str, str]] = []

    def swap(match: re.Match[str]) -> str:
        token = f"xPTMATH{len(spans)}x"
        spans.append((token, match.group(0)))
        return token

    return _MATH_PATTERN.sub(swap, text), spans


def _tex_of(span: str) -> str:
    if span.startswith("$$"):
        return span[2:-2]
    if span.startswith("\\["):
        return span[2:-2]
    return span[1:-1]


def _restore_math(
    rendered: str,
    spans: list[tuple[str, str]],
    snippets: list[str | None] | None = None,
) -> str:
    """Write each formula back, either as KaTeX markup or as literal text.

    CSDN stores KaTeX output in the ``content`` field and renders nothing else,
    so a bare ``$x$`` reaches the reader as characters. The wrappers below mirror
    what CSDN's own editor writes: ``katex--inline`` around an inline formula and
    ``katex--display`` around a block one.
    """
    for index, (token, original) in enumerate(spans):
        snippet = snippets[index] if snippets else None
        if snippet is None:
            replacement = html.escape(original, quote=False)
        else:
            wrapper = "katex--display" if original.startswith("$$") else "katex--inline"
            replacement = f'<span class="{wrapper}">{snippet}</span>'
        rendered = rendered.replace(token, replacement)
    return rendered


def render_html(markdown: str, math_renderer: MathRenderer | None = None) -> str:
    """Render Markdown to the HTML CSDN will show.

    Without a ``math_renderer`` formulas stay as ``$...$`` text: correct for
    storing Markdown, but CSDN will show them verbatim.
    """
    protected, spans = _protect_math(markdown)
    renderer = MarkdownIt("commonmark", {"html": False}).enable("table").enable("strikethrough")
    snippets = None
    if math_renderer is not None and spans:
        snippets = math_renderer([(_tex_of(original), original.startswith("$$")) for _, original in spans])
    return _restore_math(renderer.render(protected), spans, snippets)


def split_title(markdown: str, fallback: str | None = None) -> tuple[str, str]:
    """Take the first ``# `` heading as the title and drop that line from the body."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for index, line in enumerate(lines):
        match = _HEADING_PATTERN.match(line)
        if match:
            title = _TAG_CLEANUP.sub("", match.group(1)).strip()
            body = "\n".join(lines[:index] + lines[index + 1 :]).lstrip("\n")
            return title, body
    title = (fallback or "").strip()
    if not title:
        raise ArticleError("Markdown 里没有一级标题，也没有指定标题")
    return title, markdown


def build_description(markdown: str, limit: int = CSDN_DESCRIPTION_LIMIT) -> str:
    """First substantial paragraph, stripped of Markdown, cut to CSDN's 256 chars."""
    for raw in re.split(r"\n\s*\n", markdown):
        text = raw.strip()
        if not text or text.startswith(("#", "!", "|", "-", ">", "$$", "```")):
            continue
        text = _IMAGE_PATTERN.sub("", text)
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = _TAG_CLEANUP.sub("", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 40:
            continue
        if len(text) > limit:
            text = text[: limit - 1].rstrip() + "…"
        return text
    return ""


def image_refs(markdown: str) -> list[str]:
    seen: list[str] = []
    for match in _IMAGE_PATTERN.finditer(markdown):
        ref = match.group(1).strip()
        if ref not in seen:
            seen.append(ref)
    for match in _HTML_IMAGE_PATTERN.finditer(markdown):
        ref = match.group(1).strip()
        if ref not in seen:
            seen.append(ref)
    return seen


def replace_images(markdown: str, mapping: dict[str, str]) -> str:
    """Swap local image references for the URLs CSDN handed back on upload."""
    for local, remote in mapping.items():
        if local == remote:
            continue
        markdown = markdown.replace(f"]({local})", f"]({remote})")
        markdown = markdown.replace(f'src="{local}"', f'src="{remote}"')
        markdown = markdown.replace(f"src='{local}'", f"src='{remote}'")
    return markdown


def clean_tags(tags: list[str], limit: int = CSDN_TAG_LIMIT) -> list[str]:
    """CSDN takes at most five, comma-joined, and rejects the whole save beyond that."""
    cleaned: list[str] = []
    for tag in tags:
        value = tag.strip().strip(",")
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned[:limit]


def build_footer(*, source_url: str = "", source_title: str = "", license_note: str = "") -> str:
    """Attribution, license and the machine-translation disclaimer.

    Publishing a full translation is republishing a derivative work, so the
    source link is not optional decoration: it is the thing that keeps the post
    honest when the paper's license is unclear.
    """
    lines = ["---", ""]
    if source_url:
        label = source_title or source_url
        lines.append(f"> 原文：[{label}]({source_url})")
    if license_note:
        lines.append(f"> 许可：{license_note}")
    lines.append(
        "> 本文由 [PaperTrans](https://github.com/wh1090220084/papertrans) 在本机完成版面分析、"
        "OCR 与机器翻译，公式与引用经占位符保护。译文可能存在错误，引用请以原文为准。"
    )
    lines.append("")
    return "\n".join(lines)


def _squash(value: str) -> str:
    return re.sub(r"\s+", "", value)


def math_spans(text: str) -> list[str]:
    """Every math span in the text, after delimiter normalisation."""
    normalized = normalize_math_delimiters(text)
    return [match.group(0) for match in _MATH_PATTERN.finditer(normalized)]


def check_math_fidelity(markdown: str, rendered: str) -> list[str]:
    """Report every math span that did not survive rendering character for character."""
    problems: list[str] = []
    spans = math_spans(markdown)
    if not spans:
        return problems
    squeezed = _squash(rendered)
    for span in spans:
        tex = _tex_of(span)
        escaped = html.escape(span, quote=False)
        # Pre-rendered formulas no longer appear verbatim; KaTeX keeps the source
        # in an <annotation> element, which is the equivalent proof of fidelity.
        variants = {tex, repair_tex(tex)}
        # KaTeX normalises spacing (``x_{n - m}`` becomes ``x_{n-m}``), so the
        # annotation is compared with whitespace removed; nothing else is.
        annotations = [
            'encoding="application/x-tex">' + _squash(html.escape(value, quote=quoted))
            for value in variants
            for quoted in (False, True)  # KaTeX escapes the apostrophe to &#x27;
        ]
        if span in rendered or escaped in rendered or any(item in squeezed for item in annotations):
            continue
        preview = span if len(span) <= 60 else span[:57] + "..."
        problems.append(f"公式未原样保留：{preview}")
    if "\\$" in rendered:
        problems.append("出现了转义后的 \\$，MathJax 不会识别")
    if "&#36;" in rendered:
        problems.append("出现了 &#36; 实体，MathJax 不会识别")
    return problems


def prepare_article(
    markdown: str,
    *,
    title: str | None = None,
    tags: list[str] | None = None,
    description: str | None = None,
    source_url: str = "",
    source_title: str = "",
    license_note: str = "",
    append_footer: bool = True,
    math_renderer: MathRenderer | None = None,
) -> CsdnArticle:
    """Full conversion: title, body, HTML, summary, tags, footer."""
    body = normalize_math_delimiters(markdown.replace("\r\n", "\n"))
    resolved_title, body = split_title(body, fallback=title)
    if not 5 <= len(resolved_title) <= 100:
        raise ArticleError(f"标题长度需在 5–100 字之间，当前 {len(resolved_title)} 字")

    if append_footer:
        footer = build_footer(
            source_url=source_url, source_title=source_title, license_note=license_note
        )
        body = body.rstrip() + "\n\n" + footer

    summary = (description or "").strip() or build_description(body)
    if len(summary) > CSDN_DESCRIPTION_LIMIT:
        summary = summary[: CSDN_DESCRIPTION_LIMIT - 1].rstrip() + "…"

    warnings: list[str] = []
    if not summary:
        warnings.append("没有可用的摘要，CSDN 会自动截取正文开头")
    if not tags:
        warnings.append("未设置标签；公开发布时 CSDN 要求至少一个标签")

    html_output = render_html(body, math_renderer)
    math_total = len(math_spans(body))
    math_rendered = html_output.count('class="katex--inline"') + html_output.count(
        'class="katex--display"'
    )
    if math_total and math_rendered < math_total:
        warnings.append(
            f"{math_total - math_rendered} 个公式 KaTeX 渲染失败，会以原文形式显示"
        )

    return CsdnArticle(
        title=resolved_title,
        markdown=body,
        html=html_output,
        description=summary,
        tags=clean_tags(list(tags or [])),
        images=image_refs(body),
        warnings=warnings,
        math_total=math_total,
        math_rendered=math_rendered,
    )
