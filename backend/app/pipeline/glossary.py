"""Pin recurring terms to one translation.

The pipeline translates block by block, so the same English term reaches the
model independently in a heading and in a body paragraph and can come back as
two different Chinese words: "Training" became 培训 in a heading while the body
used 训练, and "policy optimization" became 政策优化 in one place and 策略优化
in another.

A term in this glossary is replaced by a placeholder before translation and
restored to the pinned wording afterwards, the same mechanism that already
protects formulas, URLs and citations. Locking is deterministic: the model never
sees the English word, so it cannot pick a different Chinese one.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

# Terms whose Chinese wording is settled and worth enforcing everywhere. Kept
# short on purpose: every locked term is a placeholder the model has to place
# correctly, and a paragraph full of placeholders reads worse.
DEFAULT_TERMS: dict[str, dict[str, str]] = {
    "zh": {
        "training": "训练",
        "pre-training": "预训练",
        "post-training": "后训练",
        "pipeline": "流水线",
        "fine-tuning": "微调",
        "supervised fine-tuning": "监督微调",
        "inference": "推理",
        "evaluation": "评估",
        "benchmark": "基准",
        "baseline": "基线",
        "ablation study": "消融研究",
        "policy optimization": "策略优化",
        "reinforcement learning": "强化学习",
        "knowledge distillation": "知识蒸馏",
        "distillation": "蒸馏",
        "encoder": "编码器",
        "decoder": "解码器",
        "dataset": "数据集",
        "annotation": "标注",
        "ground truth": "真值",
        "learning rate": "学习率",
        "loss function": "损失函数",
        "large language model": "大语言模型",
        "multimodal": "多模态",
        "reading order": "阅读顺序",
        "layout analysis": "版面分析",
        "document parsing": "文档解析",
        "optical character recognition": "光学字符识别",
        "robustness": "鲁棒性",
        "generalization": "泛化",
        "reward": "奖励",
        "architecture": "架构",
        "gradient": "梯度",
        "embedding": "嵌入",
        "attention": "注意力",
    },
}


@dataclass(frozen=True)
class TermMatch:
    source: str
    translation: str


def _pluralize(word: str) -> str | None:
    lowered = word.lower()
    if lowered.endswith("y") and len(lowered) > 1 and lowered[-2] not in "aeiou":
        return word[:-1] + "ies"
    if lowered.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    return word + "s"


def _variants(term: str) -> tuple[str, ...]:
    """Singular plus the regular plural, pluralised on the last word only."""
    words = term.split()
    plural = _pluralize(words[-1])
    if plural is None:
        return (term,)
    return (term, " ".join([*words[:-1], plural]))


def _form_pattern(form: str) -> str:
    return r"\s+".join(re.escape(word) for word in form.split())


# Raw LaTeX that survived without $...$ delimiters (an OCR block can carry a
# stray \text{...}). Rewriting a word inside it would corrupt the formula, so
# those ranges are left untouched.
_LATEX_GROUP = re.compile(r"\\[A-Za-z]+\s*\{[^{}]*\}")


def _latex_spans(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in _LATEX_GROUP.finditer(text)]


def _in_spans(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


class Glossary:
    def __init__(self, entries: Mapping[str, Mapping[str, str]]) -> None:
        self._entries = {
            code: {term: text for term, text in terms.items() if term.strip()}
            for code, terms in entries.items()
        }
        self._compiled: dict[str, tuple[re.Pattern[str], dict[str, str]] | None] = {}

    def _compile(self, language_code: str) -> tuple[re.Pattern[str], dict[str, str]] | None:
        if language_code in self._compiled:
            return self._compiled[language_code]
        lookup: dict[str, str] = {}
        forms: list[str] = []
        for term, translation in self._entries.get(language_code, {}).items():
            for form in _variants(term):
                key = " ".join(form.lower().split())
                if key in lookup:
                    continue
                lookup[key] = translation
                forms.append(form)
        if not forms:
            self._compiled[language_code] = None
            return None
        # Longest first so "supervised fine-tuning" wins over "fine-tuning".
        forms.sort(key=len, reverse=True)
        pattern = re.compile(
            r"(?<![\w-])(" + "|".join(_form_pattern(form) for form in forms) + r")(?![\w-])",
            flags=re.IGNORECASE,
        )
        compiled = (pattern, lookup)
        self._compiled[language_code] = compiled
        return compiled

    def matches(self, text: str, language_code: str) -> list[TermMatch]:
        compiled = self._compile(language_code)
        if compiled is None or not text:
            return []
        pattern, lookup = compiled
        latex = _latex_spans(text)
        found: list[TermMatch] = []
        for match in pattern.finditer(text):
            if _in_spans(match.start(), latex):
                continue
            translation = lookup.get(" ".join(match.group(0).lower().split()))
            if translation is not None:
                found.append(TermMatch(source=match.group(0), translation=translation))
        return found

    def substitute(
        self,
        text: str,
        language_code: str,
        make_placeholder: Callable[[str], str],
    ) -> str:
        """Replace locked terms with placeholders carrying their translation."""
        compiled = self._compile(language_code)
        if compiled is None or not text:
            return text
        pattern, lookup = compiled
        latex = _latex_spans(text)

        def replace(match: re.Match[str]) -> str:
            if _in_spans(match.start(), latex):
                return match.group(0)
            translation = lookup.get(" ".join(match.group(0).lower().split()))
            if translation is None:
                return match.group(0)
            return make_placeholder(translation)

        return pattern.sub(replace, text)


def load_glossary(
    path: str | Path | None = None,
    project_root: str | Path | None = None,
) -> Glossary:
    """Built-in terms, optionally extended by a JSON file.

    Lookup order: explicit ``path``, then ``PAPERTRANS_GLOSSARY``, then
    ``<project_root>/data/glossary.json``. The file maps a language code to
    source term / translation pairs and overrides built-in entries.
    """
    entries = {code: dict(terms) for code, terms in DEFAULT_TERMS.items()}
    candidate = path or os.environ.get("PAPERTRANS_GLOSSARY", "").strip()
    file_path = Path(candidate) if candidate else None
    if file_path is None and project_root is not None:
        file_path = Path(project_root) / "data" / "glossary.json"
    if file_path is not None and file_path.is_file():
        loaded = json.loads(file_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(f"{file_path}: glossary must be an object keyed by language code")
        for code, terms in loaded.items():
            if not isinstance(terms, dict):
                raise ValueError(f"{file_path}: language {code!r} must map terms to translations")
            entries.setdefault(code, {}).update({str(k): str(v) for k, v in terms.items()})
    return Glossary(entries)
