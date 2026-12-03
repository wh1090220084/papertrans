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


def test_marker_instruction_is_before_source_text():
    source_text = "Hello [[PT_1234567890abcdef_0000]]"
    prompt = build_translation_prompt(source_text, get_language("vi"))

    assert prompt.index("必须原样保留") < prompt.index(source_text)


def test_translation_engine_restores_citation_marker():
    engine = TranslationEngine(FakeTranslator())
    assert engine.translate_block("Hello [1]", get_language("vi")) == "Xin chào [1]"


def test_translation_engine_translates_text_only_display_latex():
    engine = TranslationEngine(FakeTranslator())

    result = engine.translate_block(
        r"\[\text{Hello from text-only display math}\]",
        get_language("vi"),
    )

    assert result == "Xin chào from text-only display math"


def test_translation_engine_preserves_placeholder_through_segment_fallback():
    engine = TranslationEngine(lambda _text, _target: "Dropped")

    assert engine.translate_block("Hello [1]", get_language("vi")) == "Dropped [1]"


def test_translation_engine_retries_after_lost_placeholder():
    class RetryTranslator:
        def __init__(self):
            self.calls = 0

        def translate(self, text, _target):
            self.calls += 1
            if self.calls == 1:
                return "Dropped"
            return text

    translator = RetryTranslator()
    engine = TranslationEngine(translator)

    assert engine.translate_block("Hello [1]", get_language("vi")) == "Hello [1]"
    assert translator.calls == 2


def test_translation_engine_falls_back_to_segment_translation():
    class DroppingTranslator:
        def __init__(self):
            self.calls = 0

        def translate(self, text, _target):
            self.calls += 1
            if "[[PT_" in text:
                return "Placeholder was removed"
            return f"translated:{text}"

    translator = DroppingTranslator()
    engine = TranslationEngine(translator)

    result = engine.translate_block("Hello [1] world", get_language("vi"))

    assert result == "translated:Hello [1] translated:world"
    # One attempt plus the two segments. The old code retried the identical
    # prompt first, which greedy decoding answers identically - pure waste.
    assert translator.calls == 3


def test_translation_engine_retries_with_strict_prompt_before_segments():
    class StrictAwareTranslator:
        def __init__(self):
            self.strict_calls: list[bool] = []

        def translate(self, text, _target, *, strict=False):
            self.strict_calls.append(strict)
            if "[[PT_" in text and not strict:
                return "Placeholder was removed"
            return text

    translator = StrictAwareTranslator()
    engine = TranslationEngine(translator)

    assert engine.translate_block("Hello [1] world", get_language("vi")) == "Hello [1] world"
    assert translator.strict_calls == [False, True]


def test_translation_engine_batches_blocks_and_keeps_order():
    class BatchTranslator:
        def __init__(self):
            self.batches: list[list[str]] = []

        def translate(self, _text, _target):
            raise AssertionError("batched translator must not be called per block")

        def translate_batch(self, texts, _target):
            self.batches.append(list(texts))
            return [f"t:{text}" for text in texts]

    translator = BatchTranslator()
    engine = TranslationEngine(translator, batch_size=2)

    assert engine.translate_blocks(["a", "b", "c"], get_language("vi")) == [
        "t:a",
        "t:b",
        "t:c",
    ]
    assert translator.batches == [["a", "b"], ["c"]]


def test_translation_engine_falls_back_when_a_batch_fails():
    class ExplodingBatch:
        def translate(self, text, _target):
            return f"one:{text}"

        def translate_batch(self, _texts, _target):
            raise RuntimeError("CUDA out of memory")

    engine = TranslationEngine(ExplodingBatch(), batch_size=4)

    assert engine.translate_blocks(["a", "b"], get_language("vi")) == [
        "one:a",
        "one:b",
    ]


def test_translation_engine_survives_model_underscore_normalization():
    engine = TranslationEngine(
        lambda text, _target: text.replace("__", "_")
    )

    assert engine.translate_block("Hello [1]", get_language("vi")) == "Hello [1]"


def test_translation_engine_removes_echoed_marker_instruction():
    engine = TranslationEngine(
        lambda text, _target: (
            text
            + "\n\n必须原样保留所有 [[PT_...]] 占位标记，"
            "不要删除、改写、翻译或调整顺序。"
        )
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


def test_prompt_ids_encodes_rendered_template_to_ids():
    class FakeTokenizer:
        def apply_chat_template(self, messages, add_generation_prompt=True, tokenize=True):
            # The real template returns token *strings* for tokenize=True; the
            # adapter must render first and encode afterwards.
            assert tokenize is False
            return "PROMPT|" + messages[0]["content"]

        def __call__(self, text, add_special_tokens=True):
            assert add_special_tokens is False
            assert text.startswith("PROMPT|")
            return {"input_ids": [11, 22, 33]}

    translator = HyMtTranslator("/nonexistent")

    ids = translator._prompt_ids(FakeTokenizer(), "hello", get_language("vi"), strict=False)

    assert ids == [11, 22, 33]
