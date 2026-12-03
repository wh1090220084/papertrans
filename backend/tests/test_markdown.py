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


def test_title_strips_boxed_wrapper():
    markdown = assemble_markdown(r"\boxed{CoEvo-RSI}", [], "")

    assert markdown.startswith("# CoEvo-RSI")
    assert r"\boxed" not in markdown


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


def test_text_blocks_remove_echoed_translation_instruction():
    block = Block(
        kind="paragraph",
        source_text="Hello [1].",
        translated_text=(
            "你好 [1]。\n\n"
            "必须原样保留所有 [[PT_...]] 占位标记，"
            "不要删除、改写、翻译或调整顺序。"
        ),
        asset_path=None,
    )

    markdown = assemble_markdown("Paper", [block], "")

    assert "你好 [1]。" in markdown
    assert "必须原样保留" not in markdown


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


def test_skips_prime_notation_inline_formula_fragments():
    blocks = [
        Block(
            kind="paragraph",
            source_text="We obtain pixel position p' and depth z'.",
            translated_text="我们得到像素位置 $p'$ 和深度 $z'$。",
            asset_path=None,
            page_number=6,
        ),
        Block(
            kind="formula",
            source_text=r"$$z^{\prime}$$",
            translated_text=None,
            asset_path=None,
            page_number=6,
        ),
        Block(
            kind="formula",
            source_text=r"$$\begin{array}{c} p ^ {\prime} \end{array}$$",
            translated_text=None,
            asset_path=None,
            page_number=6,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\nz^{\\prime}\n$$" not in markdown
    assert "p ^ {\\prime}" not in markdown
    assert markdown.count("$z'$") == 1
    assert markdown.count("$p'$") == 1


def test_skips_short_formula_far_from_same_page_paragraph():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"We apply \(\mathcal{L}_{mqe}\) only to synthetic data.",
            translated_text=r"我们仅将 \(\mathcal{L}_{mqe}\) 应用于合成数据。",
            asset_path=None,
            page_number=6,
        ),
        *[
            Block(
                kind="formula",
                source_text=f"$$x_{{{index}}}$$",
                translated_text=None,
                asset_path=None,
                page_number=6,
            )
            for index in range(10)
        ],
        Block(
            kind="formula",
            source_text=r"$$\mathcal{L}_{mqe}$$",
            translated_text=None,
            asset_path=None,
            page_number=6,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\n\\mathcal{L}_{mqe}\n$$" not in markdown
    assert markdown.count(r"\mathcal{L}_{mqe}") == 1


def test_skips_inline_formulas_with_spacing_and_ellipsis_variants():
    blocks = [
        Block(
            kind="paragraph",
            source_text=(
                r"The direction is \((v_{x},v_{y})\), "
                r"\(v = [p_1,p_2,\ldots,p_n]\), "
                r"\(M = \{v_{1},v_{2},\dots,v_{m}\}\), "
                r"and \(M_{prior} = \{M_1,M_2,\dots,M_t\}\)."
            ),
            translated_text=(
                r"方向为 \((v_{x},v_{y})\)，"
                r"\(v = [p_1,p_2,\ldots,p_n]\)，"
                r"\(M = \{v_{1},v_{2},\dots,v_{m}\}\)，"
                r"以及 \(M_{prior} = \{M_1,M_2,\dots,M_t\}\)。"
            ),
            asset_path=None,
            page_number=4,
        ),
        Block(
            kind="formula",
            source_text=r"$$(v_{x},\,v_{y})$$",
            translated_text=None,
            asset_path=None,
            page_number=4,
        ),
        Block(
            kind="formula",
            source_text=r"$$v\ =\ [p_1,p_2,\dots,p_n]$$",
            translated_text=None,
            asset_path=None,
            page_number=4,
        ),
        Block(
            kind="formula",
            source_text=r"$$M\;=\;\{v_1,v_2,\ldots,v_m\}$$",
            translated_text=None,
            asset_path=None,
            page_number=4,
        ),
        Block(
            kind="formula",
            source_text=r"$$M_{prior}=\{M_1,M_2,\ldots,M_t\}$$",
            translated_text=None,
            asset_path=None,
            page_number=4,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\n(v_{x}," not in markdown
    assert "$$\nv\\ =" not in markdown
    assert "$$\nM\\;" not in markdown
    assert "$$\nM_{prior}=" not in markdown
    assert markdown.count(r"(v_{x},v_{y})") == 1
    assert markdown.count(r"[p_1,p_2,\ldots,p_n]") == 1
    assert markdown.count(r"\{v_{1},v_{2},\dots,v_{m}\}") == 1
    assert markdown.count(r"\{M_1,M_2,\dots,M_t\}") == 1


def test_does_not_merge_author_line_into_abstract_on_same_page():
    # PP-DocLayoutV4 labels the author line as body text, so the translated
    # author line and the abstract are two Chinese paragraphs on page 1 that
    # both lack terminal punctuation. Only a page boundary can continue a
    # sentence, so they must stay apart.
    blocks = [
        Block(
            kind="paragraph",
            source_text="GuangJian Team, Ant Group",
            translated_text="广建团队，蚂蚁集团",
            asset_path=None,
            page_number=1,
        ),
        Block(
            kind="paragraph",
            source_text="Optical Character Recognition is evolving",
            translated_text="光学字符识别正从纯文本转录演进",
            asset_path=None,
            page_number=1,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "广建团队，蚂蚁集团\n\n光学字符识别正从纯文本转录演进" in markdown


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


def test_merges_page_continuation_across_intervening_footnote():
    blocks = [
        Block(
            kind="paragraph",
            source_text="The online HD map con-",
            translated_text="在线高清地图构——",
            asset_path=None,
            page_number=1,
        ),
        Block(
            kind="reference",
            source_text="Corresponding author note.",
            translated_text="通讯作者说明。",
            asset_path=None,
            page_number=1,
        ),
        Block(
            kind="paragraph",
            source_text="struction continues on the next page.",
            translated_text="建在下一页继续。",
            asset_path=None,
            page_number=2,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")
    source_markdown = assemble_markdown(
        "Paper",
        [
            Block(
                kind=block.kind,
                source_text=block.source_text,
                translated_text=None,
                asset_path=block.asset_path,
                page_number=block.page_number,
            )
            for block in blocks
        ],
        "",
    )

    assert "在线高清地图构建在下一页继续。" in markdown
    assert "The online HD map construction continues on the next page." in source_markdown


def test_does_not_merge_paragraphs_split_around_a_display_formula():
    blocks = [
        Block(
            kind="paragraph",
            source_text="The schedule replaces the coefficient with",
            translated_text="该方案将系数替换为",
            asset_path=None,
            page_number=1,
        ),
        Block(
            kind="formula",
            source_text="$$\\alpha_t = 1$$",
            translated_text=None,
            asset_path=None,
            page_number=1,
        ),
        Block(
            kind="paragraph",
            source_text="where t is the step.",
            translated_text="其中 t 是步数。",
            asset_path=None,
            page_number=1,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")
    source_markdown = assemble_markdown(
        "Paper",
        [
            Block(
                kind=block.kind,
                source_text=block.source_text,
                translated_text=None,
                asset_path=block.asset_path,
                page_number=block.page_number,
            )
            for block in blocks
        ],
        "",
    )

    # The equation has to stay between the two halves of the sentence.
    assert markdown.index("替换为") < markdown.index("$$") < markdown.index("是步数")
    assert source_markdown.index("coefficient with") < source_markdown.index("$$")
    assert source_markdown.index("$$") < source_markdown.index("where t is")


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


def test_skips_inline_formula_on_following_page_after_paragraph_merge():
    blocks = [
        Block(
            kind="paragraph",
            source_text=(
                r"Loss Function. We feed vector map to UVE and supervise with "
                r"the mean euclidean distance: where \( P = \{(x_i, y_i)\}_{i=0}^k \) "
                r"represents all points in \( M_{org} \), RMSE is the root mean "
                r"square error."
            ),
            translated_text=(
                r"损失函数。其中 \( P = \{(x_i, y_i)\}_{i=0}^k \) 表示 "
                r"\( M_{org} \) 中的所有点，RMSE 为均方根误差。"
            ),
            asset_path=None,
            page_number=4,
        ),
        Block(
            kind="formula",
            source_text=r"$$P=\{(x_i,y_i)\}_{i=0}^k$$",
            translated_text=None,
            asset_path=None,
            page_number=5,
        ),
        Block(
            kind="formula",
            source_text=r"$$M_{org}$$",
            translated_text=None,
            asset_path=None,
            page_number=5,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\nP=" not in markdown
    assert "$$\nM_{org}\n$$" not in markdown
    assert markdown.count(r"P = \{(x_i, y_i)\}_{i=0}^k") == 1


def test_skips_inline_formula_fragment_with_trailing_tokens():
    blocks = [
        Block(
            kind="paragraph",
            source_text=(
                r"Let \(Q = \{q_{ij}\}_{i=0,j=0}^{m,n} = "
                r"\{q_i^{ins} + q_j^{pt}\}_{i=0,j=0}^{m,n}\), then fuse them."
            ),
            translated_text=(
                r"令 \(Q = \{q_{ij}\}_{i=0,j=0}^{m,n} = "
                r"\{q_i^{ins} + q_j^{pt}\}_{i=0,j=0}^{m,n}\)，再进行融合。"
            ),
            asset_path=None,
            page_number=5,
        ),
        Block(
            kind="formula",
            source_text=(
                r"$$\{q_{i}^{ins} + q_{j}^{pt}\}_{i=0,j=0}^{m,n},\,q_{i}^{ins}$$"
            ),
            translated_text=None,
            asset_path=None,
            page_number=5,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\n\\{q_{i}^{ins}" not in markdown


def test_skips_inline_formula_with_accent_macro_noise():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"We report average precision \(\mathrm{AP}_{\tau}\) per threshold.",
            translated_text=r"我们报告每个阈值下的平均精度 \(\mathrm{AP}_{\tau}\)。",
            asset_path=None,
            page_number=5,
        ),
        Block(
            kind="formula",
            source_text=r"$$\mathrm{\dot{A}P}_{\tau}$$",
            translated_text=None,
            asset_path=None,
            page_number=5,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert r"\dot{A}P" not in markdown
    assert markdown.count(r"\mathrm{AP}_{\tau}") == 1


def test_skips_short_inline_formula_with_single_character_difference():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"\(TOP_{lt}\) and \(TOP_{lt}\) measure topology similarity.",
            translated_text=r"\(TOP_{lt}\) 和 \(TOP_{lt}\) 衡量拓扑相似度。",
            asset_path=None,
            page_number=5,
        ),
        Block(
            kind="formula",
            source_text=r"$$\begin{array}{c} TOP_{ll} \end{array}$$",
            translated_text=None,
            asset_path=None,
            page_number=5,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "TOP_{ll}" not in markdown


def test_skips_display_formula_in_paragraph_block_when_already_inline():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"The loss equals \[E = mc^2\] for every sample.",
            translated_text=r"每个样本的损失都为 \(E = mc^2\)。",
            asset_path=None,
            page_number=3,
        ),
        Block(
            kind="paragraph",
            source_text=r"\[E = mc^2\]",
            translated_text=None,
            asset_path=None,
            page_number=3,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\nE = mc^2\n$$" not in markdown
    assert markdown.count("E = mc^2") == 1


def test_keeps_distinct_short_display_formula_near_similar_inline_symbol():
    blocks = [
        Block(
            kind="paragraph",
            source_text=r"The classification weight \(L_{cls}\) is fixed.",
            translated_text=r"分类权重 \(L_{cls}\) 固定不变。",
            asset_path=None,
            page_number=3,
        ),
        Block(
            kind="formula",
            source_text=r"$$L_{box}$$",
            translated_text=None,
            asset_path=None,
            page_number=3,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\nL_{box}\n$$" in markdown


def test_skips_inline_formula_far_into_the_following_page_after_merge():
    blocks = [
        Block(
            kind="paragraph",
            source_text=(
                r"Once estimated, \(a_T, b_T, a_{\Delta}, b_{\Delta}\) are fixed "
                r"throughout CGPO."
            ),
            translated_text=(
                r"一旦估计完成，\(a_T, b_T, a_{\Delta}, b_{\Delta}\) 在 CGPO "
                r"期间保持不变。"
            ),
            asset_path=None,
            page_number=15,
        )
    ]
    blocks.extend(
        Block(
            kind="formula",
            source_text=rf"$$z_{{{index}}} = {index}$$",
            translated_text=None,
            asset_path=None,
            page_number=16,
        )
        for index in range(8)
    )
    blocks.append(
        Block(
            kind="formula",
            source_text=r"$$a_{\Delta}$$",
            translated_text=None,
            asset_path=None,
            page_number=16,
        )
    )

    markdown = assemble_markdown("Paper", blocks, "")

    assert "$$\na_{\\Delta}\n$$" not in markdown
    assert markdown.count(r"a_{\Delta}") == 1


def test_skips_table_equation_row_fragment():
    blocks = [
        Block(
            kind="formula",
            source_text=r"$$\begin{array}{c} F_{1} \\ \hline \end{array}$$",
            translated_text=None,
            asset_path=None,
            page_number=39,
        ),
        Block(
            kind="formula",
            source_text=r"$$F_{1}^{CDM} = \frac{2PR}{P+R}$$",
            translated_text=None,
            asset_path=None,
            page_number=39,
        ),
    ]

    markdown = assemble_markdown("Paper", blocks, "")

    assert "\\hline" not in markdown
    assert "F_{1}^{CDM} = \\frac{2PR}{P+R}" in markdown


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
