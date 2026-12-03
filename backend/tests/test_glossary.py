import json

from app.catalog.languages import get_language
from app.pipeline.glossary import DEFAULT_TERMS, Glossary, load_glossary
from app.pipeline.protect import protect_spans, restore_spans
from app.pipeline.translator import FakeTranslator, TranslationEngine


def test_matches_terms_case_insensitively_as_whole_words():
    glossary = Glossary({"zh": {"training": "训练", "encoder": "编码器"}})

    matches = glossary.matches("Training, TRAINING and the encoder.", "zh")

    assert [match.translation for match in matches] == ["训练", "训练", "编码器"]


def test_does_not_match_part_of_a_longer_word():
    glossary = Glossary({"zh": {"training": "训练"}})

    assert glossary.matches("The trainable head retrains nothing.", "zh") == []


def test_does_not_match_inside_a_hyphenated_compound():
    glossary = Glossary({"zh": {"training": "训练"}})

    assert glossary.matches("pre-training is different", "zh") == []


def test_longest_term_wins():
    glossary = Glossary(
        {"zh": {"fine-tuning": "微调", "supervised fine-tuning": "监督微调"}}
    )

    matches = glossary.matches("Supervised fine-tuning and fine-tuning", "zh")

    assert [match.translation for match in matches] == ["监督微调", "微调"]


def test_matches_regular_plural():
    glossary = Glossary({"zh": {"ablation study": "消融研究", "encoder": "编码器"}})

    matches = glossary.matches("Two ablation studies and several encoders.", "zh")

    assert [match.translation for match in matches] == ["消融研究", "编码器"]


def test_language_without_entries_is_a_no_op():
    glossary = Glossary({"zh": {"training": "训练"}})

    assert glossary.matches("training", "vi") == []
    assert glossary.substitute("training", "vi", lambda text: "X") == "training"


def test_default_glossary_pins_the_terms_that_drifted():
    assert DEFAULT_TERMS["zh"]["training"] == "训练"
    assert DEFAULT_TERMS["zh"]["policy optimization"] == "策略优化"


def test_protect_pins_term_to_its_translation():
    glossary = Glossary({"zh": {"training": "训练", "encoder": "编码器"}})

    protected = protect_spans(
        "4 Training of the encoder on $x_i$",
        glossary=glossary,
        language_code="zh",
    )

    assert protected.placeholder_count == 3
    assert "Training" not in protected.text
    assert "encoder" not in protected.text
    assert restore_spans(protected.text, protected) == "4 训练 of the 编码器 on $x_i$"


def test_terms_inside_formulas_are_not_locked():
    glossary = Glossary({"zh": {"attention": "注意力"}})

    protected = protect_spans(
        r"\text{attention} and $attention$ and attention",
        glossary=glossary,
        language_code="zh",
    )

    # The formula span and the bare word are protected, the raw LaTeX command
    # keeps its text: rewriting it would break the rendering.
    assert restore_spans(protected.text, protected) == (
        r"\text{attention} and $attention$ and 注意力"
    )


def test_padding_around_a_restored_term_is_dropped_between_chinese():
    glossary = Glossary({"zh": {"training": "训练"}})
    protected = protect_spans("两阶段 training 框架", glossary=glossary, language_code="zh")
    placeholder = protected.spans[0].placeholder

    # The model pads a locked term with spaces because it reads as a foreign
    # token; Chinese must not keep them.
    padded = protected.text.replace(placeholder, f" {placeholder} ")

    assert restore_spans(padded, protected) == "两阶段训练框架"


def test_space_is_kept_next_to_latin_text():
    glossary = Glossary({"zh": {"training": "训练"}})
    protected = protect_spans("4.1 training pipeline", glossary=glossary, language_code="zh")

    assert restore_spans(protected.text, protected) == "4.1 训练 pipeline"


def test_engine_locks_terms_for_chinese():
    engine = TranslationEngine(
        FakeTranslator(), glossary=Glossary({"zh": {"training": "训练"}})
    )

    assert engine.translate_block("4 Training", get_language("zh")) == "4 训练"


def test_engine_leaves_other_languages_alone():
    engine = TranslationEngine(
        FakeTranslator(), glossary=Glossary({"zh": {"training": "训练"}})
    )

    assert engine.translate_block("Hello Training", get_language("vi")) == "Xin chào Training"


def test_load_glossary_merges_project_file(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "glossary.json").write_text(
        json.dumps({"zh": {"training": "训练（自定义）", "retrieval": "检索"}}),
        encoding="utf-8",
    )

    glossary = load_glossary(project_root=tmp_path)

    matches = glossary.matches("training and retrieval", "zh")
    assert [match.translation for match in matches] == ["训练（自定义）", "检索"]
    # Built-in terms outside the override stay available.
    assert [m.translation for m in glossary.matches("baseline", "zh")] == ["基线"]


def test_load_glossary_without_file_uses_defaults(tmp_path):
    glossary = load_glossary(project_root=tmp_path)

    assert [m.translation for m in glossary.matches("training", "zh")] == ["训练"]
