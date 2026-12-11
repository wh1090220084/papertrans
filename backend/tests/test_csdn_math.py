from pathlib import Path

from app.services.csdn_math import KatexRenderer, repair_tex


def test_eqno_becomes_a_tag():
    """KaTeX has no ``\\eqno``; the number is worth keeping, so it becomes a tag."""
    assert repair_tex(r"E = mc^2, \eqno(24)") == r"E = mc^2, \tag{24}"


def test_existing_tag_wins_over_eqno():
    repaired = repair_tex(r"x = 1 \eqno(7) \tag{7}")
    assert repaired.count("\\tag") == 1


def test_bare_ampersand_is_wrapped_in_aligned():
    """OCR writes align-shaped blocks without the environment KaTeX requires."""
    repaired = repair_tex(r"a &= b \\ c &= d")
    assert repaired.startswith("\\begin{aligned}")
    assert repaired.endswith("\\end{aligned}")


def test_existing_environment_is_left_alone():
    tex = r"\begin{array}{r} a \\ b \end{array}"
    assert repair_tex(tex) == tex


def test_inline_alignment_without_linebreak_is_untouched():
    tex = r"a & b"
    assert repair_tex(tex) == tex


def test_renderer_is_unavailable_without_the_script(tmp_path: Path):
    renderer = KatexRenderer(tmp_path)
    assert renderer.available is False
    assert renderer.render([("x_i", False)]) == [None]
    assert renderer.render([]) == []
