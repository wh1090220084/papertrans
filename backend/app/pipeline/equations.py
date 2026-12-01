import re
from dataclasses import dataclass
from pathlib import Path

from app.pipeline.models import RenderedPage


@dataclass(frozen=True)
class EquationNumber:
    number: int
    bbox: tuple[float, float, float, float]


_EQUATION_NUMBER = re.compile(r"\((\d{1,3})\)")


def extract_equation_numbers(
    pdf_path: Path,
    pages: list[RenderedPage],
) -> dict[int, list[EquationNumber]]:
    try:
        import pymupdf

        result: dict[int, list[EquationNumber]] = {}
        with pymupdf.open(pdf_path) as document:
            for rendered in pages:
                pdf_page = document[rendered.page_number - 1]
                scale_x = rendered.width / pdf_page.rect.width
                scale_y = rendered.height / pdf_page.rect.height
                numbers: list[EquationNumber] = []
                for word in pdf_page.get_text("words"):
                    text = str(word[4]).strip()
                    match = _EQUATION_NUMBER.fullmatch(text)
                    if match is None:
                        continue
                    numbers.append(
                        EquationNumber(
                            number=int(match.group(1)),
                            bbox=(
                                float(word[0]) * scale_x,
                                float(word[1]) * scale_y,
                                float(word[2]) * scale_x,
                                float(word[3]) * scale_y,
                            ),
                        )
                    )
                if numbers:
                    result[rendered.page_number] = numbers
        return result
    except Exception:
        return {}


def match_equation_number(
    region_bbox: tuple[float, float, float, float],
    candidates: list[EquationNumber],
) -> EquationNumber | None:
    region_center_y = (region_bbox[1] + region_bbox[3]) / 2
    tolerance = max(4.0, (region_bbox[3] - region_bbox[1]) * 0.2)
    eligible: list[tuple[float, EquationNumber]] = []
    for candidate in candidates:
        candidate_center_y = (candidate.bbox[1] + candidate.bbox[3]) / 2
        if not (
            region_bbox[1] - tolerance
            <= candidate_center_y
            <= region_bbox[3] + tolerance
        ):
            continue
        horizontal_distance = max(0.0, region_bbox[2] - candidate.bbox[0])
        score = abs(candidate_center_y - region_center_y) + horizontal_distance * 0.01
        eligible.append((score, candidate))
    return min(eligible, key=lambda item: item[0])[1] if eligible else None
