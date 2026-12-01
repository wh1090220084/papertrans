import pytest

from app.pipeline.contracts import Block
from app.pipeline.markdown import assemble_markdown, normalize_formula_markdown


def test_assembles_text_formula_and_table_markdown():
    markdown = assemble_markdown(
        "标题",
        [
            Block(kind="paragraph", source_text="Result", translated_text="结果", asset_path=None),
            Block(kind="formula", source_text=r"$$E=mc^2$$", translated_text=None, asset_path=None),
            Block(kind="table", source_text=None, translated_text=None, asset_path="assets/t1.png"),
        ],
        "",
    )

    assert markdown.startswith("# 标题")
    assert "结果" in markdown
    assert "$$\nE=mc^2\n$$" in markdown
    assert "![Table](assets/t1.png)" in markdown


def test_uses_semantic_heading_levels_and_caption_style():
    markdown = assemble_markdown(
        "Paper",
        [
            Block(kind="heading", source_text="Method", translated_text="方法", asset_path=None),
            Block(kind="caption", source_text="Figure 1", translated_text="图 1", asset_path=None),
            Block(kind="figure", source_text=None, translated_text=None, asset_path="assets/f1.png"),
        ],
        "/media/",
    )

    assert "## 方法" in markdown
    assert "*图 1*" in markdown
    assert "![Figure](/media/assets/f1.png)" in markdown


def test_heading_strips_latex_text_wrappers_and_display_delimiters():
    markdown = assemble_markdown(
        r"\[\textbf{Hy-MT3: Practical Translation}\]",
        [
            Block(
                kind="heading",
                source_text=r"\[\textbf{3.4} \quad \textbf{Domain Analysis}\]",
                translated_text=r"\[\textbf{3.4} \quad \textbf{按域分析}\]",
                asset_path=None,
            ),
            Block(
                kind="heading",
                source_text=r"\section{3.5 Improvements}",
                translated_text=r"\section{3.5 改进}",
                asset_path=None,
            ),
        ],
        "",
    )

    assert markdown.startswith("# Hy-MT3: Practical Translation")
    assert "## 3.4 按域分析" in markdown
    assert "## 3.5 改进" in markdown
    assert r"\textbf" not in markdown
    assert r"\[" not in markdown
    assert r"\section" not in markdown


def test_title_strips_table_and_tabular_environments():
    markdown = assemble_markdown(
        r"\begin{table}\begin{tabular}{l} RT-DocLayout: Real-Time \\ Analysis \end{tabular}\end{table}",
        [],
        "",
    )

    assert markdown.startswith("# RT-DocLayout: Real-Time Analysis")
    assert r"\begin{table}" not in markdown
    assert r"\begin{tabular}" not in markdown


def test_heading_strips_align_environment_and_text_style():
    markdown = assemble_markdown(
        "Paper",
        [
            Block(
                kind="heading",
                source_text=r"\begin{align*}\textbf{References}\end{align*}",
                translated_text=r"\begin{align*}\textbf{参考文献}\end{align*}",
                asset_path=None,
            ),
            Block(
                kind="heading",
                source_text=r"\[4.2.1. \textit{OmniDocBench v1.5}\]",
                translated_text=r"\[4.2.1. \textit{OmniDocBench v1.5}\]",
                asset_path=None,
            ),
        ],
        "",
    )

    assert "## 参考文献" in markdown
    assert "## 4.2.1. OmniDocBench v1.5" in markdown
    assert r"\begin{align*}" not in markdown
    assert r"\textit" not in markdown


def test_text_blocks_convert_textbf_and_inline_latex_to_markdown():
    block = Block(
        kind="paragraph",
        source_text=r"\textbf{Benchmarks.} We evaluate \(x^2+y^2=z^2\).",
        translated_text=r"\textbf{基准测试。} 我们评估 \(x^2+y^2=z^2\)。",
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "**基准测试。** 我们评估 $x^2+y^2=z^2$。" in markdown
    assert r"\textbf" not in markdown
    assert r"\(" not in markdown


def test_text_blocks_remove_latex_text_wrappers_and_stray_closing_brace():
    block = Block(
        kind="paragraph",
        source_text=r"\text{TransRubric} is released with Hy-MT3.",
        translated_text=(
            r"\text{TransRubric} 与 Hy-MT3 一同于 "
            r"https://github.com/Tencent-Hunyuan/Hy-MT3.} 发布"
        ),
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "TransRubric 与 Hy-MT3 一同于" in markdown
    assert "https://github.com/Tencent-Hunyuan/Hy-MT3. 发布" in markdown
    assert r"\text{" not in markdown
    assert ".} 发布" not in markdown


def test_display_latex_arrays_become_display_math():
    block = Block(
        kind="paragraph",
        source_text=r"\[\begin{array}{l} \text {line one} \\ \text {line two} \end{array}\]",
        translated_text=r"\[\begin{array}{l} \text {line one} } \\ \text {line two} } \end{array}\]",
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "$$\n" + r"\begin{array}{l} \text {line one} \\ \text {line two} \end{array}" + "\n$$" in markdown
    assert r"\text {line one} }" not in markdown
    assert r"\[" not in markdown


def test_simple_align_environment_becomes_plain_display_math():
    block = Block(
        kind="formula",
        source_text=r"\begin{align*}33 \times 32 \, = \, 1056\end{align*}",
        translated_text=None,
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "$$\n" + r"33 \times 32 \, = \, 1056" + "\n$$" in markdown
    assert r"\begin{align*}" not in markdown


def test_formula_markdown_keeps_equation_number():
    formula = normalize_formula_markdown(
        r"$$\[\begin{array} { r } { E = mc^2 } \end{array}\]$$",
        equation_number=4,
    )

    assert formula == (
        "$$\n"
        + r"\begin{array} { r } { E = mc^2 } \end{array} \tag{4}"
        + "\n$$"
    )


def test_url_align_environment_becomes_markdown_list():
    block = Block(
        kind="reference",
        source_text=r"\begin{align*} ^1&\text{https://example.com/a}\\ ^2&\text{https://example.com/b} \end{align*}",
        translated_text=r"\begin{align*} ^1&\text{https://example.com/a}\\ ^2&\text{https://example.com/b} } \end{align*}",
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "1. https://example.com/a" in markdown
    assert "2. https://example.com/b" in markdown
    assert r"\begin{align*}" not in markdown
    assert r"\text{" not in markdown


def test_text_only_display_math_becomes_plain_markdown():
    block = Block(
        kind="paragraph",
        source_text=r"\[\text{Tencent Hunyuan Team}\]",
        translated_text=r"\[\text{腾讯混元团队}\]",
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "\n\n腾讯混元团队\n" in markdown
    assert r"\text{" not in markdown
    assert "$$" not in markdown


def test_skips_short_inline_formula_already_present_in_neighbor_text():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"where \( d_h \) is the head dimension.",
            translated_text=r"其中 \( d_h \) 表示头维度。",
            asset_path=None,
        ),
        Block("paragraph", "Filler 1", "填充 1", None),
        Block("paragraph", "Filler 2", "填充 2", None),
        Block("paragraph", "Filler 3", "填充 3", None),
        Block(
            kind="formula",
            source_text=r"$$d_h$$",
            translated_text=None,
            asset_path=None,
        ),
        Block(
            kind="paragraph",
            source_text="The next paragraph.",
            translated_text="下一段。",
            asset_path=None,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\nd_h\n$$" not in markdown
    assert markdown.count("d_h") == 1


def test_keeps_numbered_inline_formula_even_when_present_in_neighbor_text():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"where \( d_h \) is the head dimension.",
            translated_text=r"其中 \( d_h \) 表示头维度。",
            asset_path=None,
        ),
        Block(
            kind="formula",
            source_text=r"$$d_h \tag{1}$$",
            translated_text=None,
            asset_path=None,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\nd_h \\tag{1}\n$$" in markdown


def test_skips_array_wrapped_inline_formula_present_in_neighbor_text():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"The relation satisfies \(S_{i,j}=-S_{j,i}\).",
            translated_text=r"该关系满足 \(S_{i,j}=-S_{j,i}\)。",
            asset_path=None,
        ),
        Block(
            kind="formula",
            source_text=r"$$\begin{array}{l}(S_{i,j}=-S_{j,i})\end{array}$$",
            translated_text=None,
            asset_path=None,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert r"\begin{array}{l}(S_{i,j}=-S_{j,i})\end{array}" not in markdown
    assert markdown.count("S_{i,j}=-S_{j,i}") == 1


def test_skips_combined_lambda_formula_present_as_separate_inline_math():
    blocks = [
        Block(
            kind="paragraph",
            source_text=(
                r"with \( \lambda_{\mathrm{cls}} = 4\), "
                r"\( \lambda_{\mathrm{bbox}} = 5\), "
                r"\( \lambda_{\mathrm{giou}} = 2\), "
                r"\( \lambda_{\mathrm{mask}} = 5\), "
                r"and \( \lambda_{\mathrm{dice}} = 5\)."
            ),
            translated_text=(
                r"其中 \( \lambda_{\mathrm{cls}} = 4\)、"
                r"\( \lambda_{\mathrm{bbox}} = 5\)、"
                r"\( \lambda_{\mathrm{giou}} = 2\)、"
                r"\( \lambda_{\mathrm{mask}} = 5\)、"
                r"\( \lambda_{\mathrm{dice}} = 5\)。"
            ),
            asset_path=None,
        ),
        Block(
            kind="formula",
            source_text=(
                "$$\n"
                + r"\lambda_{\mathrm{cls}}\,=\,4,\,"
                r"\lambda_{\mathrm{bbox}}\,=\,5"
                + "\n$$"
            ),
            translated_text=None,
            asset_path=None,
        ),
        Block(
            kind="formula",
            source_text=(
                "$$\n"
                + r"\lambda_{\rm giou}=2, \lambda_{\rm mask}=5, "
                r"\lambda_{\rm dice}=5."
                + "\n$$"
            ),
            translated_text=None,
            asset_path=None,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\n" + r"\lambda_{\mathrm{cls}}" not in markdown
    assert "$$\n" + r"\lambda_{\rm giou}" not in markdown
    assert markdown.count(r"\lambda_{\mathrm{cls}}") == 1


def test_merges_paragraph_continued_on_next_page():
    blocks = [
        Block(
            kind="paragraph",
            source_text="RT-DocLayout unifies",
            translated_text="RT-DocLayout 通过统一",
            asset_path=None,
            page_number=2,
        ),
        Block(
            kind="paragraph",
            source_text="classification and reading order.",
            translated_text="分类与阅读顺序。",
            asset_path=None,
            page_number=3,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "RT-DocLayout 通过统一分类与阅读顺序。" in markdown
    assert markdown.count("RT-DocLayout 通过统一") == 1


def test_merges_hyphenated_word_split_across_pages():
    blocks = [
        Block(
            kind="paragraph",
            source_text="We evaluate RT-",
            translated_text="我们评估 RT-",
            asset_path=None,
            page_number=8,
        ),
        Block(
            kind="paragraph",
            source_text="DocLayout on the benchmark.",
            translated_text="DocLayout 基准。",
            asset_path=None,
            page_number=9,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "RT-DocLayout 基准。" in markdown
    assert "RT-\n\nDocLayout" not in markdown


def test_does_not_merge_complete_sentence_across_pages():
    blocks = [
        Block(
            kind="paragraph",
            source_text="First page ends.",
            translated_text="第一页结束。",
            asset_path=None,
            page_number=2,
        ),
        Block(
            kind="paragraph",
            source_text="Second page starts.",
            translated_text="第二页开始。",
            asset_path=None,
            page_number=3,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "第一页结束。\n\n第二页开始。" in markdown


def test_does_not_merge_into_new_table_paragraph():
    blocks = [
        Block(
            kind="paragraph",
            source_text="The model trains",
            translated_text="该模型训练",
            asset_path=None,
            page_number=9,
        ),
        Block(
            kind="paragraph",
            source_text="Table 1 reports results.",
            translated_text="表1展示了结果。",
            asset_path=None,
            page_number=10,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "该模型训练\n\n表1展示了结果。" in markdown


def test_sentence_like_heading_is_emitted_as_paragraph():
    block = Block(
        kind="heading",
        source_text="Table 3 reports the results.",
        translated_text="表3报告了结果。",
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "\n\n表3报告了结果。\n" in markdown
    assert "## 表3报告了结果。" not in markdown


@pytest.mark.parametrize("asset_path", ["../secret.png", "assets/../../secret.png", "/absolute.png"])
def test_rejects_unsafe_asset_paths(asset_path: str):
    with pytest.raises(ValueError):
        assemble_markdown(
            "Paper",
            [Block(kind="table", source_text=None, translated_text=None, asset_path=asset_path)],
            "",
        )
