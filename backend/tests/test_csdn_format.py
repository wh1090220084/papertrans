from markdown_it import MarkdownIt

from app.services.csdn_format import (
    CSDN_DESCRIPTION_LIMIT,
    ArticleError,
    build_description,
    check_math_fidelity,
    clean_tags,
    image_refs,
    math_spans,
    normalize_math_delimiters,
    prepare_article,
    render_html,
    split_title,
)

SAMPLE = """# MiniMax-M4：在计算约束下扩展模型智能

我们提出 MiniMax-M4，其中 $H_{q} = 128$ 个查询头共享单个键值头，
每个 token 缓存一个维度为 $d_{h} = 256$ 的向量 $c_{j} \\in \\mathbb{R}^{d_{h}}$。

$$
q_{ij}^* = concat[ q_i^{ins}, f_i^{ins} ] + concat[ q_j^{pt}, f_j^{pt} ]. \\tag{10}
$$
"""


def _control_render(markdown: str) -> str:
    """Rendering without placeholder protection, i.e. what CSDN would receive if
    we simply handed it the Markdown."""
    renderer = MarkdownIt("commonmark", {"html": False}).enable("table").enable("strikethrough")
    return renderer.render(markdown)


def test_title_comes_from_first_heading_and_leaves_the_body():
    title, body = split_title("# 标题在这里\n\n正文第一段。")
    assert title == "标题在这里"
    assert body == "正文第一段。"
    assert "#" not in body


def test_missing_heading_needs_an_explicit_title():
    try:
        split_title("没有标题的正文")
    except ArticleError as error:
        assert "标题" in str(error)
    else:  # pragma: no cover - the call must raise
        raise AssertionError("expected ArticleError")


def test_inline_math_survives_underscores():
    html = render_html("其中 $q_i^{ins}$ 是实例级查询。")
    assert "$q_i^{ins}$" in html
    assert "<em>" not in html


def test_unprotected_rendering_breaks_display_math():
    """The regression this module exists for.

    CommonMark does not treat an intraword underscore (``q_i``) as emphasis, so a
    lone inline formula often survives by luck. A closing brace before the
    underscore (``\\boldsymbol{c}_{j}``) is punctuation, which does open emphasis,
    so display formulas break reliably.
    """
    broken = _control_render("$$\n\\boldsymbol{c}_{j}=[\\boldsymbol{c}_{j}^{R}]\n$$")
    assert "<em>" in broken
    assert "\\boldsymbol{c}_{j}" not in broken


def test_backslash_escapes_are_the_other_failure_mode():
    """``\\%`` is a Markdown escape, so an unprotected render loses the backslash
    and MathJax receives ``$20%$``."""
    assert "\\%" not in _control_render("占比 $20\\%$")
    assert "$20\\%$" in render_html("占比 $20\\%$")


def test_display_math_keeps_its_tag():
    html = render_html(SAMPLE)
    assert "\\tag{10}" in html
    assert "q_i^{ins}" in html
    assert "<em>" not in html


def test_backslash_escapes_are_not_eaten():
    html = render_html("占比 $20\\%$ 与 $a \\times b$。")
    assert "$20\\%$" in html
    assert "$a \\times b$" in html


def test_check_math_fidelity_reports_escaped_dollars():
    problems = check_math_fidelity("公式 $x_i$ 在这里", "<p>公式 \\$x_i\\$ 在这里</p>")
    assert problems
    assert any("\\$" in problem for problem in problems)


def test_check_math_fidelity_passes_for_our_render():
    problems = check_math_fidelity(SAMPLE, render_html(SAMPLE))
    assert problems == []


def test_bracket_delimiters_become_dollars():
    assert normalize_math_delimiters("行内 \\(x_i\\) 结束") == "行内 $x_i$ 结束"
    assert normalize_math_delimiters("块 \\[x_i\\] 结束") == "块 $$x_i$$ 结束"


def test_math_spans_counts_display_once():
    spans = math_spans("$$a$$ 与 $b$ 与 $$c$$")
    assert len(spans) == 3
    assert sum(1 for span in spans if span.startswith("$$")) == 2


def test_description_strips_markdown_and_fits_the_limit():
    long_text = "# 标题\n\n## 章节\n\n" + "这是一段很长的正文。" * 40
    description = build_description(long_text)
    assert len(description) <= CSDN_DESCRIPTION_LIMIT
    assert description.endswith("…")
    assert "##" not in description


def test_tags_are_deduped_and_capped():
    tags = clean_tags(["a", "b", "a", "c", "d", "e", "f", ""])
    assert tags == ["a", "b", "c", "d", "e"]


def test_images_are_collected_once_each():
    markdown = "![Figure](assets/a.png)\n\n![Figure](assets/a.png)\n\n![Table](assets/b.png)"
    assert image_refs(markdown) == ["assets/a.png", "assets/b.png"]


def test_footer_carries_source_and_disclaimer():
    article = prepare_article(
        SAMPLE, tags=["论文翻译"], source_url="https://arxiv.org/abs/2601.00001"
    )
    assert "https://arxiv.org/abs/2601.00001" in article.markdown
    assert "机器翻译" in article.markdown
    assert "https://arxiv.org/abs/2601.00001" in article.html


def test_title_length_is_validated():
    try:
        prepare_article("# 短\n\n正文。", tags=["x"])
    except ArticleError as error:
        assert "5–100" in str(error)
    else:  # pragma: no cover - the call must raise
        raise AssertionError("expected ArticleError")


def test_prepare_article_keeps_math_through_the_whole_pipeline():
    article = prepare_article(SAMPLE, tags=["论文翻译"])
    assert check_math_fidelity(article.markdown, article.html) == []
    assert article.title.startswith("MiniMax-M4")
    assert article.description


def _fake_renderer(items: list[tuple[str, bool]]) -> list[str | None]:
    return ['<span class="katex">stub</span>' for _ in items]


def test_pre_rendered_math_uses_csdn_wrappers():
    """CSDN stores KaTeX markup, never a bare dollar sign."""
    article = prepare_article(SAMPLE, tags=["x"], math_renderer=_fake_renderer)
    assert '$' not in article.html
    assert 'class="katex--inline"' in article.html
    assert 'class="katex--display"' in article.html
    assert article.math_total == article.math_rendered


def test_renderer_failure_falls_back_to_the_source_text():
    def refuse(items):
        return [None for _ in items]

    article = prepare_article(SAMPLE, tags=["x"], math_renderer=refuse)
    assert "$H_{q} = 128$" in article.html
    assert article.math_rendered == 0
    assert any("KaTeX" in warning for warning in article.warnings)


def test_fidelity_accepts_the_annotation_kaTeX_writes():
    rendered = (
        '<p><span class="katex--inline"><span class="katex">'
        '<annotation encoding="application/x-tex">x_i</annotation>'
        "</span></span></p>"
    )
    assert check_math_fidelity("公式 $x_i$ 在这里", rendered) == []
