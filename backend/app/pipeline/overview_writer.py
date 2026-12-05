"""Assemble the overview artifacts.

``overview.md`` must stand on its own: opened a year later, outside the application,
it should still say what it covers and how it was produced.
"""

from datetime import datetime
from pathlib import Path
from typing import Any

from app.pipeline.artifacts import write_json_atomic, write_text_atomic


def _page_label(start: int | None, end: int | None) -> str:
    if start is None:
        return ""
    if end is None or end == start:
        return f"原文第 {start} 页"
    return f"原文第 {start}–{end} 页"


def render_overview_markdown(
    *,
    title: str,
    authors: str,
    venue: str,
    narrative: str,
    sections: list[dict[str, Any]],
    short: str,
    long: str,
    meta: dict[str, Any],
) -> str:
    lines: list[str] = [f"# {title} 导读", ""]
    if authors:
        lines.extend([f"> {authors}", ">"])
    lines.append(f"> {venue}")
    lines.extend(["", "## 总述", "", narrative.strip(), "", "## 逐节导读", ""])

    for section in sections:
        lines.extend([f"### {section['heading']}", ""])
        content = (section.get("content_md") or "").strip()
        if content:
            lines.extend([content, ""])
        quote = section.get("quote")
        if quote:
            lines.extend([f'> 原文引用: "{quote}"', ""])
        page = _page_label(section.get("page_start"), section.get("page_end"))
        if page:
            lines.extend([f"*{page}*", ""])

    if short or long:
        lines.extend(["## 汇报速用", ""])
        if short:
            lines.extend(["### 30 秒", "", short.strip(), ""])
        if long:
            lines.extend(["### 3 分钟", "", long.strip(), ""])

    generated = meta.get("generated_at") or datetime.now().isoformat(timespec="seconds")
    lines.extend(
        [
            "---",
            "",
            (
                f"本导读由 {meta.get('model', '未知模型')} 生成于 {generated} · "
                f"提示版本 v{meta.get('prompt_version')} · "
                f"输入 source.md 指纹 {str(meta.get('source_hash', ''))[:12]} · "
                f"{len(sections)} 节 + 总述 + 汇报速用"
            ),
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def write_overview_artifacts(
    paper_dir: Path,
    *,
    markdown_text: str,
    payload: dict[str, Any],
) -> None:
    write_json_atomic(Path(paper_dir) / "overview.json", payload)
    write_text_atomic(Path(paper_dir) / "overview.md", markdown_text)
