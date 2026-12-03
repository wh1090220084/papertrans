import gc
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from app.schemas.language import Language
from app.pipeline.protect import (
    PlaceholderError,
    ProtectedText,
    protect_spans,
    restore_spans,
    strip_prompt_echo,
)


class TranslationError(RuntimeError):
    pass


class Translator(Protocol):
    def translate(self, text: str, target: Language) -> str: ...


def build_translation_prompt(source_text: str, target: Language) -> str:
    instruction = (
        f"将以下文本翻译为{target.zh_name}，注意只需要输出翻译后的结果，不要额外解释：\n\n"
    )
    if "[[PT_" in source_text:
        instruction += (
            "必须原样保留所有 [[PT_...]] 占位标记，"
            "不要删除、改写、翻译或调整顺序。"
            "\n\n"
        )
    return instruction + source_text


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

    def unload(self) -> None:
        """Drop the weights so the VRAM goes back to the driver.

        ``Hy-MT3-7B`` is roughly 15 GB in bf16. The pipeline object lives for the
        whole server process, so without an explicit drop the weights stay
        resident long after the last job finished.
        """
        model, tokenizer = self.model, self.tokenizer
        if model is None and tokenizer is None:
            return
        self.model = None
        self.tokenizer = None
        del model
        del tokenizer
        gc.collect()
        self._clear_cuda()

    @staticmethod
    def _clear_cuda() -> None:
        try:
            import torch
        except ImportError:
            return
        if not torch.cuda.is_available():
            return
        try:
            torch.cuda.synchronize()
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
        except Exception:  # noqa: BLE001 - releasing is best effort
            pass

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

    def unload(self) -> None:
        """Ask the backing translator to release its weights, if it can."""
        unload = getattr(self.translator, "unload", None)
        if callable(unload):
            unload()

    def translate_block(self, source_text: str, target: Language) -> str:
        protected = protect_spans(source_text)
        try:
            try:
                return self._translate_protected(protected, target)
            except PlaceholderError:
                try:
                    return self._translate_protected(protected, target)
                except PlaceholderError:
                    translated = self._translate_segments(protected, target)
                    return restore_spans(translated, protected)
        except TranslationError:
            raise
        except Exception as exc:
            raise TranslationError(f"translation failed: {exc}") from exc

    def _translate_protected(
        self,
        protected: ProtectedText,
        target: Language,
    ) -> str:
        translated_parts = [
            self._translate(part, target).strip()
            for part in _split_text(protected.text, self.max_chars)
        ]
        translated = strip_prompt_echo(
            "\n".join(part for part in translated_parts if part)
        )
        return restore_spans(translated, protected)

    def _translate_segments(
        self,
        protected: ProtectedText,
        target: Language,
    ) -> str:
        placeholders = {span.placeholder for span in protected.spans}
        pattern = re.compile(
            "(" + "|".join(re.escape(placeholder) for placeholder in placeholders) + ")"
        )
        output: list[str] = []
        for piece in pattern.split(protected.text):
            if not piece:
                continue
            if piece in placeholders:
                output.append(piece)
                continue
            leading = piece[0].isspace()
            trailing = piece[-1].isspace()
            core = piece.strip()
            if not core:
                output.append(piece)
                continue
            translated = self._translate(core, target).strip()
            output.append(
                (" " if leading else "") + translated + (" " if trailing else "")
            )
        return "".join(output).strip()
