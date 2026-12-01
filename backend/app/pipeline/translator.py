from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from app.schemas.language import Language
from app.pipeline.protect import protect_spans, restore_spans


class TranslationError(RuntimeError):
    pass


class Translator(Protocol):
    def translate(self, text: str, target: Language) -> str: ...


def build_translation_prompt(source_text: str, target: Language) -> str:
    return (
        f"将以下文本翻译为{target.zh_name}，注意只需要输出翻译后的结果，不要额外解释：\n\n"
        f"{source_text}"
    )


class FakeTranslator:
    def translate(self, text: str, _target: Language) -> str:
        return text.replace("Hello", "Xin chào")


class HyMtTranslator:
    def __init__(
        self,
        model_path: str | Path,
        *,
        max_new_tokens: int = 4096,
        device_map: str = "auto",
    ) -> None:
        self.model_path = Path(model_path)
        self.max_new_tokens = max_new_tokens
        self.device_map = device_map
        self.tokenizer: Any | None = None
        self.model: Any | None = None

    def _load_components(self) -> tuple[Any, Any]:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(
            str(self.model_path),
            trust_remote_code=True,
            local_files_only=True,
        )
        model = AutoModelForCausalLM.from_pretrained(
            str(self.model_path),
            dtype=torch.bfloat16,
            device_map=self.device_map,
            trust_remote_code=True,
            local_files_only=True,
        )
        return tokenizer, model.eval()

    def _load(self) -> tuple[Any, Any]:
        if self.tokenizer is None or self.model is None:
            self.tokenizer, self.model = self._load_components()
        return self.tokenizer, self.model

    def translate(self, text: str, target: Language) -> str:
        tokenizer, model = self._load()
        messages = [
            {
                "role": "user",
                "content": build_translation_prompt(text, target),
            }
        ]
        inputs = tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            return_tensors="pt",
        ).to(model.device)

        import torch

        with torch.inference_mode():
            output = model.generate(
                **inputs,
                max_new_tokens=self.max_new_tokens,
                do_sample=False,
            )
        new_tokens = output[0][inputs["input_ids"].shape[-1] :]
        result = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
        if not result:
            raise TranslationError("Translation model returned empty output")
        return result


def _split_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    current: list[str] = []
    current_length = 0
    for token in text.split():
        additional = len(token) + (1 if current else 0)
        if current and current_length + additional > max_chars:
            parts.append(" ".join(current))
            current = [token]
            current_length = len(token)
        else:
            current.append(token)
            current_length += additional
    if current:
        parts.append(" ".join(current))
    return parts


class TranslationEngine:
    def __init__(
        self,
        translator: Translator | Callable[[str, Language], str],
        *,
        max_chars: int = 3000,
    ) -> None:
        self.translator = translator
        self.max_chars = max_chars

    def _translate(self, text: str, target: Language) -> str:
        if callable(self.translator):
            return self.translator(text, target)
        return self.translator.translate(text, target)

    def translate_block(self, source_text: str, target: Language) -> str:
        protected = protect_spans(source_text)
        translated_parts: list[str] = []
        try:
            for part in _split_text(protected.text, self.max_chars):
                translated_parts.append(self._translate(part, target).strip())
            translated = "\n".join(part for part in translated_parts if part)
            return restore_spans(translated, protected)
        except TranslationError:
            raise
        except Exception as exc:
            raise TranslationError(f"translation failed: {exc}") from exc
