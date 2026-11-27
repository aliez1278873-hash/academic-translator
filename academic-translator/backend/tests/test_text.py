"""文本处理与公式保护测试。

对应需求「六、学术翻译 Prompt」「数学公式保护」「专业术语处理」中
可离线严格验证的部分：公式/代码/引用编号必须能够**精确还原**。
"""

from __future__ import annotations

import pytest

from app.utils.text import (
    SENT_OPEN,
    SENT_CLOSE,
    clean_extracted_text,
    collect_invariants,
    protect_non_translatable,
    restore_partial,
    restore_protected,
    summarize_for_log,
    truncate_text,
)

ACADEMIC_SAMPLE = (
    "We propose a novel attention mechanism, which achieves 95.3% accuracy on ImageNet [12]. "
    "The loss is $L = -\\sum_{i} y_i \\log p_i$ and we set the learning rate to 1e-3. "
    "Our implementation calls torch.nn.functional.softmax inside the forward pass. "
    "As shown in Fig. 3 and Eq. (5), the model outperforms the baseline (p < 0.05). "
    "See https://arxiv.org/abs/1706.03762 for details."
)


def test_clean_merges_hyphenated_line_breaks():
    assert (
        clean_extracted_text("We pro-\npose a novel archi-\ntecture.")
        == "We propose a novel architecture."
    )


def test_clean_preserves_paragraph_boundaries():
    result = clean_extracted_text("First line\nsecond.\n\nSecond para\ncontinues.")
    assert result == "First line second.\n\nSecond para continues."


def test_clean_collapses_extra_spaces():
    assert clean_extracted_text("a   b\t\tc") == "a b c"


def test_clean_handles_empty_input():
    assert clean_extracted_text("") == ""


def test_protect_and_restore_is_lossless():
    """最关键的性质：无论保护了多少内容，还原后必须与原文逐字节一致。"""
    result = protect_non_translatable(ACADEMIC_SAMPLE)
    assert result.count > 0, "学术样例中应当识别出可保护内容"
    assert restore_protected(result.text, result.placeholders) == ACADEMIC_SAMPLE


@pytest.mark.parametrize("text", ["Use f($x$) here.", "Call `f($x$)` here."])
def test_protection_does_not_nest_tokens_inside_protected_code(text):
    protected = protect_non_translatable(text)
    assert restore_protected(protected.text, protected.placeholders) == text


def test_visible_marker_streaming_is_correct_at_every_split_point():
    text = "Figure 3 and $x^2$ stay intact."
    protected = protect_non_translatable(text)
    for offset in range(len(protected.text) + 1):
        first, pending = restore_partial(protected.text[:offset], protected.placeholders)
        second, pending = restore_partial(pending + protected.text[offset:], protected.placeholders)
        last, pending = restore_partial(pending, protected.placeholders, flush=True)
        assert first + second + last == text, offset
        assert not pending


def test_protected_text_has_no_visible_formula():
    """公式必须从模型可见文本中移除。"""
    result = protect_non_translatable(ACADEMIC_SAMPLE)
    assert "\\sum" not in result.text
    assert "$L =" not in result.text


def test_protection_keeps_latex_intact_when_model_reorders():
    """模型调整了占位符周围文字时，公式仍应原样还原。"""
    result = protect_non_translatable(ACADEMIC_SAMPLE)
    distorted = result.text.replace("mechanism", " 机制").replace("accuracy", "准确率 ")
    restored = restore_protected(distorted, result.placeholders)
    assert "\\sum_{i} y_i \\log p_i" in restored
    assert "ImageNet [12]" in restored
    assert "Fig. 3" in restored
    assert "\ue000" not in restored and "\ue001" not in restored


def test_restore_tolerates_spaces_inside_sentinel():
    """模型可能在哨兵内部插入空格，仍需正确还原。"""
    result = protect_non_translatable("The value is $x^2$ here.")
    assert result.count == 1
    key = next(iter(result.placeholders))
    index = key[len(SENT_OPEN):-len(SENT_CLOSE)]
    mangled = result.text.replace(key, f"{SENT_OPEN} {index} {SENT_CLOSE}")
    assert restore_protected(mangled, result.placeholders) == "The value is $x^2$ here."


def test_orphan_sentinels_are_stripped():
    """模型漏掉/编造哨兵时，不能让私用区字符泄漏到译文里。"""
    result = protect_non_translatable("Formula $a+b$ and $c+d$ here.")
    dropped = result.text.replace(next(iter(result.placeholders)), "")
    cleaned = restore_protected(dropped, result.placeholders)
    assert "\ue000" not in cleaned and "\ue001" not in cleaned


def test_protection_can_be_disabled():
    result = protect_non_translatable(ACADEMIC_SAMPLE, enabled=False)
    assert result.count == 0
    assert result.text == ACADEMIC_SAMPLE


def test_streaming_restore_never_leaks_sentinels():
    """流式增量按字符切分时，还原结果必须与整体还原一致且不泄漏哨兵。"""
    result = protect_non_translatable(ACADEMIC_SAMPLE)
    buffer = ""
    output = ""
    for char in result.text:
        buffer += char
        safe, buffer = restore_partial(buffer, result.placeholders)
        output += safe
    tail, _ = restore_partial(buffer, result.placeholders, flush=True)
    output += tail

    assert output == restore_protected(result.text, result.placeholders)
    assert "\ue000" not in output and "\ue001" not in output


def test_streaming_restore_discards_unclosed_sentinel_on_flush():
    safe, remainder = restore_partial(f"tail text {SENT_OPEN}12", {}, flush=True)
    assert safe == "tail text "
    assert remainder == ""


def test_citation_and_figure_refs_are_preserved():
    result = protect_non_translatable("As shown in Fig. 3 and [45], see Table 2.")
    restored = restore_protected(result.text, result.placeholders)
    assert restored == "As shown in Fig. 3 and [45], see Table 2."
    assert result.count == 3


def test_code_identifiers_are_preserved():
    text = "Call torch.nn.functional.softmax and use num_layers in the model."
    result = protect_non_translatable(text)
    restored = restore_protected(result.text, result.placeholders)
    assert restored == text


def test_greek_letters_and_symbols_are_preserved():
    text = "Let \u03b1 and \u03b2 be hyperparameters, where \u03b1 \u2264 1."
    result = protect_non_translatable(text)
    restored = restore_protected(result.text, result.placeholders)
    assert restored == text


def test_plain_prose_is_not_over_protected():
    """纯散文不应被大量保护，否则译文会变成一堆占位符。"""
    result = protect_non_translatable(
        "This paper studies the problem of machine translation for academic papers."
    )
    assert result.count == 0


def test_truncate_prefers_sentence_boundary():
    text = "First sentence here. Second sentence here. Third sentence here."

    # 窗口内存在完整句子边界时，应在句号处断开
    assert truncate_text(text, 45) == "First sentence here. Second sentence here."

    # 窗口内只有部分句子时，退到词边界，绝不切断单词
    truncated = truncate_text(text, 40)
    assert len(truncated) <= 40
    assert truncated == "First sentence here. Second sentence"
    assert not truncated.endswith(("sente", "sent", "sen"))


def test_truncate_keeps_paragraph_boundary():
    text = "Para one text here.\n\nPara two text here."
    assert truncate_text(text, 30) == "Para one text here."


def test_truncate_returns_text_unchanged_when_short_enough():
    assert truncate_text("short text", 100) == "short text"


def test_summarize_for_log_limits_length():
    assert summarize_for_log("x" * 200) == "x" * 60 + "…"
    assert summarize_for_log("short") == "short"


def test_collect_invariants_finds_numbers_and_citations():
    invariants = collect_invariants(ACADEMIC_SAMPLE)
    flat = [item for values in invariants.values() for item in values]
    assert any("[12]" in item for item in flat)
    assert any("Fig. 3" in item for item in flat)
