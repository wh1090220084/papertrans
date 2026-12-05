from pathlib import Path

from app.pipeline.overview import (
    MIN_SECTION_TARGET,
    build_outline,
    cjk_count,
    classify_role,
    flag_unverified_numbers,
    parse_spoken,
    quote_is_anchored,
    split_quote,
    target_total_chars,
)
from app.pipeline.overview_writer import render_overview_markdown

BODY = "This section explains the mechanism in plain prose. " * 20
LONG = "The authors describe what the step does and why it is required. " * 30


def _paper() -> str:
    return "\n".join(
        [
            "# Test Paper",
            "",
            "Jane Doe, John Roe",
            "",
            "$$",
            "\\text{Some University}",
            "$$",
            "",
            "## Abstract",
            "",
            "We solve the mismatch problem. " * 10,
            "",
            "## 1 Introduction",
            "",
            BODY,
            "",
            "## Problem Definition",
            "",
            LONG,
            "",
            "## 2 Related Work",
            "",
            BODY,
            "",
            "## 3 Method",
            "",
            BODY,
            "",
            "## 3.1 Step One",
            "",
            LONG,
            "",
            "## 3.2 Step Two",
            "",
            LONG,
            "",
            "## 4 Experiments",
            "",
            BODY,
            "",
            "## 5 Conclusion",
            "",
            LONG,
            "",
            "## References",
            "",
            "[1] Someone. A paper. 2024. " * 30,
            "",
            "## A Appendix Details",
            "",
            LONG,
            "",
            "## B Scope and Limitations",
            "",
            LONG,
            "",
            "## Prompt A: Shared Skeleton",
            "",
            LONG,
        ]
    )


def test_outline_groups_subsections_and_drops_references():
    outline = build_outline(_paper())

    headings = [section.heading for section in outline.sections]
    assert "3 Method" in headings
    assert "3.1 Step One" not in headings
    assert all("References" not in heading for heading in headings)
    assert all("Appendix Details" not in heading for heading in headings)
    assert all("Prompt A" not in heading for heading in headings)

    # A promoted paragraph belongs to the section it sits in, not to a new one.
    assert any("Problem Definition" in section.text for section in outline.sections if section.heading == "1 Introduction")


def test_outline_keeps_only_relevant_appendix_sections():
    outline = build_outline(_paper())

    appendix = [section for section in outline.sections if section.role == "appendix"]
    assert [section.heading for section in appendix] == ["B Scope and Limitations"]


def test_outline_roles_are_classified_from_numbered_headings():
    outline = build_outline(_paper())
    roles = {section.heading: section.role for section in outline.sections}

    assert roles["1 Introduction"] == "introduction"
    assert roles["2 Related Work"] == "related_work"
    assert roles["3 Method"] == "method"
    assert roles["4 Experiments"] == "experiment"
    assert roles["5 Conclusion"] == "conclusion"


def test_abstract_is_not_a_section_but_is_kept_for_the_narrative():
    outline = build_outline(_paper())

    assert all(section.heading != "Abstract" for section in outline.sections)
    assert "We solve the mismatch problem" in outline.abstract


def test_references_do_not_inflate_the_length_budget():
    with_references = build_outline(_paper())
    without_references = build_outline(
        "\n".join(line for line in _paper().splitlines() if "A paper. 2024" not in line)
    )

    assert with_references.target_chars == without_references.target_chars


def test_target_scales_with_body_and_is_clamped():
    assert target_total_chars(10_000) == 1_500
    assert target_total_chars(40_000) == int(round(0.13 * 40_000))
    assert target_total_chars(100_000) == 6_000


def test_section_targets_respect_the_floor_and_ceiling():
    outline = build_outline(_paper())

    assert all(section.target_chars >= MIN_SECTION_TARGET for section in outline.sections)
    assert all(section.target_chars <= 1_400 for section in outline.sections)


def test_classify_role_ignores_numbering():
    assert classify_role("3.1 Model-Harness Co-Evolution") == "unknown"
    assert classify_role("4.2 Main Results") == "experiment"
    assert classify_role("A.1 Common Setup") == "experiment"
    assert classify_role("E Meta-Agent Prompts") == "unknown"


def test_quote_is_anchored_only_when_it_appears_verbatim():
    source = "The model emits XML tool calls, while the harness expects JSON."

    assert quote_is_anchored("The model emits XML tool calls", source)
    assert not quote_is_anchored("The model always emits JSON", source)
    assert not quote_is_anchored("short", source)


def test_quote_handles_ellipsis_segments():
    source = "First the curator retrieves evidence. Later the editors pick a base."

    assert quote_is_anchored(
        "First the curator retrieves evidence … Later the editors pick a base",
        source,
    )


def test_split_quote_removes_the_line_from_the_body():
    guide = '正文内容。\n\n> 原文引用: "some verbatim sentence"\n'

    content, quote = split_quote(guide)

    assert quote == "some verbatim sentence"
    assert "原文引用" not in content
    assert content == "正文内容。"


def test_unverified_numbers_are_marked_not_silently_dropped():
    source = "Accuracy reaches 68.39% on the hand subset."
    guide = "准确率达到 68.39%，另一项为 91.80%。"

    marked, missing = flag_unverified_numbers(guide, source)

    assert "68.39%" in marked
    assert "91.80%" not in marked
    assert "[数字待核对]" in marked
    assert missing == ["91.80%"]


def test_small_integers_are_not_treated_as_claims():
    guide = "第 3 轮之后开始回升。"
    marked, missing = flag_unverified_numbers(guide, "The run has ten rounds.")

    assert marked == guide
    assert missing == []


def test_parse_spoken_splits_the_two_lengths():
    short, long = parse_spoken("【30 秒】\n短版内容\n\n【3 分钟】\n长版内容")

    assert short == "短版内容"
    assert long == "长版内容"


def test_parse_spoken_leaves_a_missing_block_empty_instead_of_duplicating():
    # A truncated response stops before the second marker; repeating the first block
    # as the three-minute version was the bug this guards.
    short, long = parse_spoken("【30 秒】\n被截断的一段")

    assert short == "被截断的一段"
    assert long == ""


def test_parse_spoken_returns_nothing_when_the_model_ignores_the_format():
    assert parse_spoken("模型直接写了一段没有标记的文字") == ("", "")


def test_render_markdown_carries_quotes_pages_and_provenance():
    markdown = render_overview_markdown(
        title="Test Paper",
        authors="Jane Doe",
        venue="原文未标注",
        narrative="总述正文。",
        sections=[
            {
                "heading": "3 Method",
                "content_md": "方法导读。",
                "quote": "The authors describe what the step does",
                "page_start": 2,
                "page_end": 4,
            }
        ],
        short="三十秒。",
        long="三分钟。",
        meta={
            "model": "test-model",
            "prompt_version": 1,
            "source_hash": "abcdef1234567890",
            "generated_at": "2026-12-05T09:00:00",
        },
    )

    assert "# Test Paper 导读" in markdown
    assert "## 总述" in markdown
    assert "> 原文引用: \"The authors describe what the step does\"" in markdown
    assert "原文第 2–4 页" in markdown
    assert "test-model" in markdown
    assert "## 汇报速用" in markdown


def test_cjk_count_ignores_latin_and_punctuation():
    assert cjk_count("中文 3 个 汉字") == 5
    assert cjk_count("no chinese here") == 0
