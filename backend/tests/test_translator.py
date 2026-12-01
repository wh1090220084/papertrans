import pytest

from app.catalog.languages import get_language
from app.pipeline.translator import (
    FakeTranslator,
    HyMtTranslator,
    TranslationEngine,
    TranslationError,
    build_translation_prompt,
)


class _FakeTokenizer:
    def apply_chat_template(self, _messages, **_kwargs):
        import torch
        from transformers import BatchEncoding

        return BatchEncoding({"input_ids": torch.tensor([[1, 2, 3]])})

    def decode(self, _tokens, skip_special_tokens=True):
        assert skip_special_tokens is True
        return "Xin chào"


class _FakeModel:
    device = "cpu"

    def __init__(self):
        self.calls = 0

    def generate(self, **inputs):
        import torch

        self.calls += 1
        prompt = inputs["input_ids"]
        return torch.cat([prompt, torch.tensor([[4, 5]])], dim=1)


class _CountingTranslator(HyMtTranslator):
    def __init__(self):
        super().__init__("unused")
        self.loads = 0
        self.fake_tokenizer = _FakeTokenizer()
        self.fake_model = _FakeModel()

    def _load_components(self):
        self.loads += 1
        return self.fake_tokenizer, self.fake_model


def test_builds_official_translation_prompt():
    prompt = build_translation_prompt("Hello", get_language("vi"))
    assert "越南语" in prompt
    assert "Hello" in prompt
    assert "只需要输出翻译后的结果" in prompt


def test_translation_engine_restores_citation_marker():
    engine = TranslationEngine(FakeTranslator())
    assert engine.translate_block("Hello [1]", get_language("vi")) == "Xin chào [1]"


def test_translation_engine_rejects_lost_placeholder():
    engine = TranslationEngine(lambda _text, _target: "Dropped")
    with pytest.raises(TranslationError):
        engine.translate_block("Hello [1]", get_language("vi"))


def test_translation_engine_survives_model_underscore_normalization():
    engine = TranslationEngine(
        lambda text, _target: text.replace("__", "_")
    )

    assert engine.translate_block("Hello [1]", get_language("vi")) == "Hello [1]"


def test_translation_engine_splits_oversized_text():
    calls: list[str] = []

    def translator(text: str, _target) -> str:
        calls.append(text)
        return text

    engine = TranslationEngine(translator, max_chars=12)
    result = engine.translate_block("First sentence. Second sentence. Third.", get_language("vi"))

    assert "Third." in result
    assert len(calls) > 1
    assert all(len(call) <= 12 for call in calls)


def test_real_adapter_loads_once():
    translator = _CountingTranslator()
    language = get_language("vi")

    assert translator.translate("Hello", language) == "Xin chào"
    assert translator.translate("Again", language) == "Xin chào"
    assert translator.loads == 1
    assert translator.fake_model.calls == 2


def test_model_failure_is_wrapped():
    class Broken:
        def translate(self, _text, _target):
            raise RuntimeError("CUDA out of memory")

    engine = TranslationEngine(Broken())
    with pytest.raises(TranslationError, match="translation"):
        engine.translate_block("Hello", get_language("vi"))
