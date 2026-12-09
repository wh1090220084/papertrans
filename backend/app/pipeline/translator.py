import gc
import inspect
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from app.schemas.language import Language

logger = logging.getLogger(__name__)
from app.pipeline.glossary import Glossary
from app.pipeline.protect import (
    PlaceholderError,
    ProtectedText,
    protect_spans,
    restore_spans,
    strip_prompt_echo,
)


class TranslationError(RuntimeError):
    """The model produced unusable output.

    Transient by nature (a bad batch, a truncated reply), so the worker may retry.
    """

    retryable = True


class Translator(Protocol):
    def translate(self, text: str, target: Language) -> str: ...


def build_translation_prompt(
    source_text: str,
    target: Language,
    *,
    strict: bool = False,
) -> str:
    instruction = (
        f"将以下文本翻译为{target.zh_name}，注意只需要输出翻译后的结果，不要额外解释：\n\n"
    )
    if "[[PT_" in source_text:
        instruction += (
            "必须原样保留所有 [[PT_...]] 占位标记，"
            "不要删除、改写、翻译或调整顺序。"
            "\n\n"
        )
    if strict:
        # A second attempt with the identical prompt is useless: greedy decoding
        # is deterministic, so the model returns the same broken placeholder set.
        # Changing the instruction is what actually gives the retry a chance.
        instruction = (
            "严格模式：逐字检查输出中的每一个 [[PT_...]] 标记，"
            "必须与输入中的标记一字不差、数量一致、顺序一致。\n" + instruction
        )
    return instruction + source_text


def _vram_suffix() -> str:
    """`` allocated=..G reserved=..G`` for log lines, or nothing without CUDA."""
    try:
        import torch
    except ImportError:
        return ""
    try:
        if not torch.cuda.is_available():
            return ""
        return (
            f" allocated={torch.cuda.memory_allocated() / 2**30:.1f}G"
            f" reserved={torch.cuda.memory_reserved() / 2**30:.1f}G"
        )
    except Exception:  # noqa: BLE001 - logging must never break a load
        return ""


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

        # transformers 5.x pulls compiled kernels from the Hub on the first
        # forward pass and verifies the publisher's trust over the network. With
        # no token or no connectivity that check fails and *every* batch raises,
        # which looks like a hang because it waits about a minute first. The
        # eager implementation is fast enough for a 7B translation model.
        os.environ.setdefault("USE_HUB_KERNELS", "NO")

        logger.info("loading translation weights from %s", self.model_path.name)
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
            use_kernels=False,
        )
        logger.info(
            "translation weights loaded attn=%s device=%s%s",
            getattr(model.config, "_attn_implementation", None),
            next(model.parameters()).device,
            _vram_suffix(),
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
        logger.info("releasing translation weights%s", _vram_suffix())
        self.model = None
        self.tokenizer = None
        del model
        del tokenizer
        gc.collect()
        self._clear_cuda()
        logger.info("translation weights released%s", _vram_suffix())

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

    def translate(self, text: str, target: Language, *, strict: bool = False) -> str:
        tokenizer, model = self._load()
        messages = [
            {
                "role": "user",
                "content": build_translation_prompt(text, target, strict=strict),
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

    def translate_batch(
        self,
        texts: list[str],
        target: Language,
        *,
        strict: bool = False,
    ) -> list[str]:
        """Translate several blocks in one greedy pass.

        One block per forward pass leaves the GPU almost idle: on a 3090 the
        single-stream decode is bound by weight reads, so batching 4-8 blocks
        costs barely more than one. Padding is done by hand on the left so every
        row shares the same prompt length and the decoded slice lines up.
        """
        if not texts:
            return []
        if len(texts) == 1:
            return [self.translate(texts[0], target, strict=strict)]
        tokenizer, model = self._load()
        id_lists = [
            self._prompt_ids(tokenizer, text, target, strict=strict) for text in texts
        ]

        import torch

        width = max(len(ids) for ids in id_lists)
        pad_id = tokenizer.pad_token_id
        if pad_id is None:
            pad_id = tokenizer.eos_token_id
        input_ids = torch.full((len(id_lists), width), pad_id, dtype=torch.long)
        attention_mask = torch.zeros((len(id_lists), width), dtype=torch.long)
        for row, ids in enumerate(id_lists):
            input_ids[row, width - len(ids) :] = torch.tensor(ids, dtype=torch.long)
            attention_mask[row, width - len(ids) :] = 1
        input_ids = input_ids.to(model.device)
        attention_mask = attention_mask.to(model.device)

        with torch.inference_mode():
            output = model.generate(
                input_ids=input_ids,
                attention_mask=attention_mask,
                max_new_tokens=self.max_new_tokens,
                do_sample=False,
                pad_token_id=pad_id,
            )
        new_tokens = output[:, width:]
        results = [
            tokenizer.decode(row, skip_special_tokens=True).strip()
            for row in new_tokens
        ]
        empty = [index for index, text in enumerate(results) if not text]
        if empty:
            raise TranslationError(
                f"Translation model returned empty output for rows {empty}"
            )
        return results

    def _prompt_ids(
        self,
        tokenizer: Any,
        text: str,
        target: Language,
        *,
        strict: bool,
    ) -> list[int]:
        rendered = tokenizer.apply_chat_template(
            [
                {
                    "role": "user",
                    "content": build_translation_prompt(text, target, strict=strict),
                }
            ],
            add_generation_prompt=True,
            tokenize=False,
        )
        # ``tokenize=True`` hands back token strings for this template, so encode
        # the rendered text explicitly to get ids.
        return list(tokenizer(rendered, add_special_tokens=False)["input_ids"])


def _accepts_strict(translator: Translator | Callable[[str, Language], str]) -> bool:
    if callable(translator) and not hasattr(translator, "translate"):
        return False
    try:
        parameters = inspect.signature(translator.translate).parameters
    except (AttributeError, TypeError, ValueError):
        return False
    return "strict" in parameters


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
        batch_size: int = 4,
        glossary: Glossary | None = None,
    ) -> None:
        self.translator = translator
        self.max_chars = max_chars
        self.batch_size = max(1, batch_size)
        self.glossary = glossary
        self._supports_strict = _accepts_strict(translator)

    def _translate(self, text: str, target: Language, *, strict: bool = False) -> str:
        if callable(self.translator):
            return self.translator(text, target)
        if strict and self._supports_strict:
            return self.translator.translate(text, target, strict=True)
        return self.translator.translate(text, target)

    def unload(self) -> None:
        """Ask the backing translator to release its weights, if it can."""
        unload = getattr(self.translator, "unload", None)
        if callable(unload):
            unload()

    def translate_block(self, source_text: str, target: Language) -> str:
        return self.translate_blocks([source_text], target)[0]

    def translate_blocks(self, texts: list[str], target: Language) -> list[str]:
        """Translate several blocks, batching the model calls.

        A paper is mostly short paragraphs. Running one greedy pass per block
        leaves the GPU waiting on weight reads for every single block; grouping
        them into batches of ``batch_size`` amortises that cost.
        """
        results: list[str] = []
        for start in range(0, len(texts), self.batch_size):
            results.extend(
                self._translate_chunk(texts[start : start + self.batch_size], target)
            )
        return results

    def _translate_chunk(self, texts: list[str], target: Language) -> list[str]:
        if not texts:
            return []
        protected = [
            protect_spans(text, glossary=self.glossary, language_code=target.code)
            for text in texts
        ]
        parts: list[str] = []
        owners: list[int] = []
        for index, item in enumerate(protected):
            for part in _split_text(item.text, self.max_chars):
                parts.append(part)
                owners.append(index)

        try:
            translated_parts = self._translate_parts(parts, target)
        except TranslationError:
            raise
        except Exception as exc:
            raise TranslationError(f"translation failed: {exc}") from exc

        grouped: list[list[str]] = [[] for _ in texts]
        for index, part in enumerate(translated_parts):
            grouped[owners[index]].append(part)

        results: list[str] = []
        for index, item in enumerate(protected):
            joined = strip_prompt_echo(
                "\n".join(part.strip() for part in grouped[index] if part.strip())
            )
            try:
                results.append(restore_spans(joined, item))
            except PlaceholderError:
                results.append(self._recover_placeholders(texts[index], target))
        return results

    def _translate_parts(self, parts: list[str], target: Language) -> list[str]:
        if not parts:
            return []
        batch = getattr(self.translator, "translate_batch", None)
        if not callable(batch):
            return [self._translate(part, target) for part in parts]
        results: list[str] = []
        # A long block is split into several parts, so the number of parts can
        # exceed the batch size; keep each model call within that bound.
        for start in range(0, len(parts), self.batch_size):
            window = parts[start : start + self.batch_size]
            try:
                results.extend(batch(window, target))
            except Exception:  # noqa: BLE001 - a failed batch must not lose the block
                results.extend(self._translate(part, target) for part in window)
        return results

    def _recover_placeholders(self, text: str, target: Language) -> str:
        """Retry a block whose placeholders came back broken.

        Greedy decoding is deterministic, so re-running the identical prompt
        returns the identical broken output. The retry only has a chance if the
        instruction changes, which is what ``strict`` does.
        """
        protected = protect_spans(text, glossary=self.glossary, language_code=target.code)
        if self._supports_strict:
            try:
                translated = [
                    self._translate(part, target, strict=True).strip()
                    for part in _split_text(protected.text, self.max_chars)
                ]
                joined = strip_prompt_echo(
                    "\n".join(part for part in translated if part)
                )
                return restore_spans(joined, protected)
            except PlaceholderError:
                pass
        translated = self._translate_segments(protected, target)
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
