"""Dry run for the CSDN publish path: render, check, print, send nothing.

The two things worth verifying before any request leaves the machine are the
ones that fail silently on CSDN's side:

1. ``$`` survives into the HTML. If it becomes ``\\$`` or ``&#36;``, MathJax
   ignores the formula and the page shows raw LaTeX.
2. Underscores inside formulas are not eaten by Markdown's emphasis rule.
   ``$q_i^{ins}$`` turning into ``$q<em>i^{ins}$`` is not a rendering bug you
   notice in a log; it only shows up on the published page.

Both are checked by requiring every math span to appear character for character
in the rendered HTML.

Usage:
    python scripts/csdn_dry_run.py                       # newest translated.md
    python scripts/csdn_dry_run.py --file path/to.md --tags 论文翻译,多模态
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.csdn_math import KatexRenderer  # noqa: E402
from app.services.csdn_format import (  # noqa: E402
    CSDN_DESCRIPTION_LIMIT,
    ArticleError,
    check_math_fidelity,
    math_spans,
    prepare_article,
)


def newest_translation() -> Path:
    candidates = sorted(
        ROOT.glob("data/papers/*/translated.md"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    if not candidates:
        raise SystemExit("data/papers 下没有 translated.md，先跑一篇论文或手动指定 --file")
    return candidates[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="CSDN 发布前检查（不联网）")
    parser.add_argument("--file", type=Path, default=None, help="要发布的 Markdown")
    parser.add_argument("--title", default=None, help="覆盖从 H1 摘出的标题")
    parser.add_argument("--tags", default="论文翻译,论文阅读", help="逗号分隔，最多 5 个")
    parser.add_argument("--source-url", default="", help="原文链接，写进文末出处")
    parser.add_argument("--license", default="", help="许可说明，写进文末")
    parser.add_argument("--no-footer", action="store_true", help="不追加出处与声明")
    args = parser.parse_args()

    path = args.file or newest_translation()
    if not path.exists():
        raise SystemExit(f"文件不存在：{path}")
    source = path.read_text(encoding="utf-8")

    renderer = KatexRenderer(ROOT)
    try:
        article = prepare_article(
            source,
            title=args.title,
            tags=[t for t in args.tags.split(",") if t.strip()],
            source_url=args.source_url,
            license_note=args.license,
            append_footer=not args.no_footer,
            math_renderer=renderer.render if renderer.available else None,
        )
    except ArticleError as error:
        print(f"预检失败：{error}")
        return 2

    problems = check_math_fidelity(article.markdown, article.html)
    payload = json.dumps(
        {
            "title": article.title,
            "markdowncontent": article.markdown,
            "content": article.html,
            "tags": ",".join(article.tags),
            "Description": article.description,
        },
        ensure_ascii=False,
    )

    print(f"文件      {path.relative_to(ROOT)}")
    print(f"标题      {article.title}（{len(article.title)} 字）")
    print(f"摘要      {len(article.description)}/{CSDN_DESCRIPTION_LIMIT} 字")
    print(f"标签      {', '.join(article.tags) or '（空）'}")
    print(f"正文      {len(article.markdown)} 字符 Markdown → {len(article.html)} 字符 HTML")
    print(f"请求体    {len(payload.encode('utf-8')) / 1024:.1f} KB")
    spans = math_spans(article.markdown)
    display = sum(1 for span in spans if span.startswith("$$"))
    print(
        f"公式      {len(spans)} 处（行间 {display} / 行内 {len(spans) - display}），"
        f"KaTeX 渲染 {article.math_rendered} 处"
    )

    missing = [
        ref
        for ref in article.images
        if not ref.startswith(("http://", "https://", "data:"))
        and not (path.parent / ref).exists()
    ]
    print(f"图片      {len(article.images)} 张，缺文件 {len(missing)} 张")
    for ref in missing[:5]:
        print(f"          ! {ref}")

    control = MarkdownIt("commonmark", {"html": False}).enable("table").enable("strikethrough")
    unprotected = control.render(article.markdown)
    broken = [span for span in spans if span not in unprotected and span.replace(" ", "") not in unprotected]
    broken_display = sum(1 for span in broken if span.startswith("$$"))
    print(
        f"对照组    不做占位保护直接渲染：{len(broken)}/{len(spans)} 个公式被打断"
        f"（行间 {broken_display} / 行内 {len(broken) - broken_display}），"
        f"<em> {unprotected.count('<em>')} 处"
    )

    print()
    if problems:
        print(f"公式保真：{len(problems)} 个问题")
        for item in problems[:10]:
            print(f"  ✗ {item}")
    else:
        print("公式保真：全部原样保留（$ 未被转义，下划线未被当作强调）")

    sample = article.markdown.find("$")
    if sample >= 0:
        raw = article.markdown[sample : sample + 80].split("\n")[0]
        rendered = 'class="katex' in article.html
        print(f"\n样例行    {raw[:70]}")
        print(f"HTML 中  {'已渲染为 KaTeX 容器' if rendered else '以 $ 原文保留'}")

    for warning in article.warnings:
        print(f"提示      {warning}")

    print("\n结论      " + ("可以发（未发任何请求）" if not problems else "先修公式再发"))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
