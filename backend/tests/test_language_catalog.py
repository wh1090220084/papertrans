import pytest

from app.catalog.languages import LANGUAGES, get_language


def test_catalog_contains_all_hy_mt3_languages():
    assert len(LANGUAGES) == 102
    assert len({language.code for language in LANGUAGES}) == 102


def test_catalog_preserves_official_variant_codes():
    assert get_language("vi").zh_name == "越南语"
    assert get_language("kk").zh_name == "阿拉伯字母哈萨克语"
    assert get_language("kk-Cyrl").zh_name == "西里尔哈萨克语"
    assert get_language("mn").zh_name == "传统蒙古语"
    assert get_language("mn-Cyrl").zh_name == "西里尔蒙古语"
    assert get_language("zh-TR").zh_name == "繁体中文"


def test_unknown_language_is_rejected():
    with pytest.raises(KeyError):
        get_language("unknown")
