from pathlib import Path

import pymupdf

from app.pipeline.equations import (
    EquationNumber,
    extract_equation_numbers,
    match_equation_number,
)
from app.pipeline.models import RenderedPage


def test_matches_number_to_formula_by_vertical_position():
    candidates = [
        EquationNumber(1, (480.0, 110.0, 500.0, 122.0)),
        EquationNumber(2, (480.0, 310.0, 500.0, 322.0)),
    ]

    matched = match_equation_number((100.0, 100.0, 400.0, 130.0), candidates)

    assert matched == candidates[0]


def test_does_not_match_number_on_different_vertical_position():
    candidates = [EquationNumber(1, (480.0, 300.0, 500.0, 312.0))]

    assert match_equation_number((100.0, 100.0, 400.0, 130.0), candidates) is None


def test_extracts_equation_numbers_from_pdf_words(tmp_path: Path):
    pdf_path = tmp_path / "equation.pdf"
    document = pymupdf.open()
    page = document.new_page(width=100, height=100)
    page.insert_text((82, 20), "(1)", fontsize=10)
    document.save(pdf_path)
    document.close()
    image_path = tmp_path / "page.png"
    image_path.write_bytes(b"unused")
    pages = [
        RenderedPage(
            page_number=1,
            image_path=image_path,
            width=200,
            height=200,
            text="",
        )
    ]

    numbers = extract_equation_numbers(pdf_path, pages)

    assert [number.number for number in numbers[1]] == [1]
