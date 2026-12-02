import pytest

from app.pipeline.protect import protect_spans, restore_spans


def test_protects_formula_citation_and_url_then_restores_exactly():
    text = r"Our method $x_i=\alpha y_i$ improves [12], see https://example.com/a."
    protected = protect_spans(text)

    assert protected.placeholder_count == 3
    assert "$x_i" not in protected.text
    assert "[12]" not in protected.text
    assert restore_spans(protected.text, protected) == text


def test_protects_display_formula_doi_and_code_identifier():
    text = r"Use `model.fit()` as in $$E=mc^2$$ with DOI 10.1000/xyz-123."
    protected = protect_spans(text)

    assert protected.placeholder_count == 3
    assert restore_spans(protected.text, protected) == text


def test_protects_latex_delimited_inline_and_display_formulas():
    text = r"Use \(x_i=\alpha y_i\) and \[\begin{array}{l} E=mc^2 \end{array}\]."
    protected = protect_spans(text)

    assert protected.placeholder_count == 2
    assert r"\(" not in protected.text
    assert r"\[" not in protected.text
    assert restore_spans(protected.text, protected) == text


def test_text_only_display_latex_is_unwrapped_before_protection():
    protected = protect_spans(
        r"\[\text{Another line of work takes inspiration from 3D reconstruction.}\]"
    )

    assert protected.placeholder_count == 0
    assert protected.text == "Another line of work takes inspiration from 3D reconstruction."


def test_restore_rejects_missing_or_duplicated_placeholders():
    protected = protect_spans("See [1].")
    placeholder = protected.spans[0].placeholder

    with pytest.raises(ValueError):
        restore_spans("No marker", protected)
    with pytest.raises(ValueError):
        restore_spans(f"{placeholder} {placeholder}", protected)


def test_restore_accepts_unique_single_bracket_placeholder_variant():
    protected = protect_spans("See [1].")
    placeholder = protected.spans[0].placeholder
    variant = placeholder.replace("[[", "[").replace("]]", "]")

    assert restore_spans(f"See {variant}.", protected) == "See [1]."


def test_placeholders_are_not_reused_between_calls():
    first = protect_spans("See [1].")
    second = protect_spans("See [1].")
    assert first.text != second.text
