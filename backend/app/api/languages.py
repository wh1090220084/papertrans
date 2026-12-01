from fastapi import APIRouter

from app.catalog.languages import ordered_languages
from app.schemas.language import Language

router = APIRouter(tags=["languages"])


@router.get("/languages", response_model=list[Language])
def list_languages() -> list[Language]:
    return ordered_languages()
