"""文本预处理工具。

职责：
1. `clean_extracted_text`：清理从 PDF 选区拿到的文本（软换行、连字符断词、多余空白）。
2. `protect_non_translatable` / `restore_protected`：把公式、LaTeX、代码、标识符等
   非翻译内容替换为「占位哨兵」，翻译完成后再原样还原。

设计动机：仅靠提示词约束模型「不要改动公式」并不可靠。占位符方案把公式
从模型视野中物理移除，从根本上保证 **数学公式、代码、引用编号不被破坏**。

哨兵使用可见的 ASCII 标记 [[KEEP:1]]。不可见私用区字符容易被模型丢弃，
留下没有语义的数字；完整性检查仍负责拦截遗漏或损坏的内容。
"""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# 文本清理
# ---------------------------------------------------------------------------

# 行尾连字符断词： "trans-\nlation" -> "translation"
_HYPHEN_BREAK = re.compile(r"([A-Za-z])-\s*\n\s*([a-z])")
# 中文行尾断行（无连字符）直接拼接
_CJK_BREAK = re.compile(r"([\u4e00-\u9fff])\s*\n\s*([\u4e00-\u9fff])")
# 行内换行 -> 空格
_INLINE_BREAK = re.compile(r"[ \t]*\n[ \t]*")
_MULTI_SPACE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE = re.compile(r"\n{3,}")
_PARA_MARK = "\x00PARA\x00"

# 连字与印刷符号规范化
_LIGATURES: tuple[tuple[str, str], ...] = (
    ("\ufb00", "ff"),
    ("\ufb01", "fi"),
    ("\ufb02", "fl"),
    ("\ufb03", "ffi"),
    ("\ufb04", "ffl"),
    ("\u2019", "'"),
    ("\u2018", "'"),
    ("\u201c", '"'),
    ("\u201d", '"'),
    ("\u2013", "-"),
    ("\u2014", "-"),
    ("\u00a0", " "),
)


def clean_extracted_text(raw: str) -> str:
    """把 PDF 选区文本规整为可翻译的纯文本。

    处理：连字符合并、软换行合并、多余空白压缩、连字/引号规范化。
    注意：**保留段落边界**（空行仍然保留），段落结构对翻译质量有影响。
    """
    if not raw:
        return ""

    text = raw.replace("\r\n", "\n").replace("\r", "\n")

    for src, dst in _LIGATURES:
        text = text.replace(src, dst)

    # 先处理连字符断词与中文断行，再处理剩余的行内换行
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = _CJK_BREAK.sub(r"\1\2", text)

    # 保护段落分隔：先把空行标记出来，行内换行压缩为空格后再还原
    text = re.sub(r"\n[ \t]*\n", _PARA_MARK, text)
    text = _INLINE_BREAK.sub(" ", text)
    text = text.replace(_PARA_MARK, "\n\n")

    text = _MULTI_SPACE.sub(" ", text)
    text = _MULTI_NEWLINE.sub("\n\n", text)
    return text.strip()


#: 截断文本时按优先级尝试的边界；越靠前越"干净"。
_BOUNDARIES: tuple[str, ...] = ("\n\n", "。", ". ", "！", "？", "! ", "? ", "；", "; ", "，", ", ", " ")


def truncate_text(text: str, limit: int) -> str:
    """按字符数截断，**按优先级**选择最自然的断点。

    算法：依次尝试每种边界（段落 > 中文句号 > 英文句号 > ... > 空格），
    取该边界在窗口内的**最后一个**位置；一旦找到落在窗口后段（>= 长度的 60%）
    的断点就采用，这样既能控制长度，又不会为了"凑"一个句号而砍掉大半内容。
    """
    if limit <= 0 or len(text) <= limit:
        return text

    window = text[:limit]
    minimum = limit * 0.6

    for boundary in _BOUNDARIES:
        index = window.rfind(boundary)
        if index >= minimum:
            return window[: index + len(boundary)].strip()
        # 段落边界即使靠前也优先接受（保留完整段落更自然）
        if boundary == "\n\n" and index != -1:
            return window[: index + len(boundary)].strip()

    return window.strip()


def count_chars(text: str) -> int:
    return len(text or "")


def summarize_for_log(text: str, limit: int = 60) -> str:
    """生成用于日志/历史的短摘要，避免日志里塞入整篇论文。"""
    flat = re.sub(r"\s+", " ", (text or "").strip())
    if len(flat) <= limit:
        return flat
    return flat[:limit] + "…"


# ---------------------------------------------------------------------------
# 非翻译内容保护
# ---------------------------------------------------------------------------

_SENT_OPEN = "[[KEEP:"
_SENT_CLOSE = "]]"

#: 公开别名（服务层做流式增量还原时需要）
SENT_OPEN = _SENT_OPEN
SENT_CLOSE = _SENT_CLOSE

#: 哨兵正则：私用区字符 + 序号
_SENTINEL_RE = re.compile(rf"{re.escape(_SENT_OPEN)}(\d+){re.escape(_SENT_CLOSE)}")
#: 宽松匹配（模型可能插入空格或换行）
_SENTINEL_LOOSE_RE = re.compile(
    rf"{re.escape(_SENT_OPEN)}\s*(\d+)\s*{re.escape(_SENT_CLOSE)}"
)


def make_sentinel(index: int) -> str:
    return f"{_SENT_OPEN}{index}{_SENT_CLOSE}"


@dataclass(frozen=True)
class ProtectRule:
    """一条保护规则。"""

    kind: str
    pattern: re.Pattern[str]
    #: 命中的文本短于该长度时不予保护（避免过度保护）
    min_len: int = 0


# 顺序敏感：越具体的模式越靠前，避免被宽泛模式抢先命中。
PROTECT_RULES: tuple[ProtectRule, ...] = (
    # --- 块级 LaTeX ---
    ProtectRule("math_block", re.compile(r"\$\$.+?\$\$", re.DOTALL)),
    ProtectRule("math_block", re.compile(r"\\\[.+?\\\]", re.DOTALL)),
    ProtectRule(
        "math_block",
        re.compile(
            r"\\begin\{(?:equation|align|eqnarray|gather|array|matrix|cases|split|multline)\*?\}"
            r".+?"
            r"\\end\{(?:equation|align|eqnarray|gather|array|matrix|cases|split|multline)\*?\}",
            re.DOTALL,
        ),
    ),
    # --- 行内 LaTeX（不含换行，避免跨段吞并）---
    ProtectRule("math_inline", re.compile(r"\$[^$\n]{1,400}?\$")),
    ProtectRule("math_inline", re.compile(r"\\\(.+?\\\)", re.DOTALL)),
    # --- 代码 ---
    ProtectRule("code_block", re.compile(r"```.*?```", re.DOTALL)),
    ProtectRule("code_inline", re.compile(r"`[^`\n]{1,200}`")),
    # --- 引用编号 ---
    ProtectRule("citation", re.compile(r"\[\s*\d{1,4}(?:\s*[-\u2013]\s*\d{1,4})?(?:\s*,\s*\d{1,4})*\s*\]")),
    ProtectRule(
        "citation",
        re.compile(
            r"\[\s*[A-Z][A-Za-z\-']+(?:\s+(?:et\s+al\.?|and|&)\s*[A-Za-z\-']*)?"
            r"\s*,\s*\d{4}[a-z]?\s*\]"
        ),
    ),
    # --- 图表 / 公式 / 章节编号 ---
    ProtectRule(
        "figure_ref",
        re.compile(
            r"\b(?:Fig(?:ure)?s?|Tab(?:le)?s?|Eq(?:uation)?s?|Alg(?:orithm)?s?|"
            r"Sec(?:tion)?s?|Chap(?:ter)?s?|Appendix|Lemma|Theorem|Definition|"
            r"Corollary|Proposition)\.?\s*\(?\d+(?:\.\d+)*\)?",
            re.IGNORECASE,
        ),
    ),
    # --- URL / DOI / 邮箱 ---
    ProtectRule("url", re.compile(r"(?:https?://|www\.)[^\s<>\"']+")),
    ProtectRule("url", re.compile(r"\b(?:doi|DOI)\s*:?\s*10\.\d{4,9}/[^\s]+")),
    ProtectRule("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")),
    # --- 数学表达式片段（含比较/运算符，且带数字）---
    ProtectRule(
        "math_expr",
        re.compile(
            r"(?:[A-Za-z]\w*\s*[<>=≤≥]\s*\d+(?:\.\d+)?)"
            r"|(?:\d+(?:\.\d+)?\s*[<>=≤≥]\s*[A-Za-z]\w*)"
        ),
        min_len=4,
    ),
    # --- 科学计数法 / 带单位的量 ---
    ProtectRule("sci_number", re.compile(r"\b\d+(?:\.\d+)?\s*[×x]\s*10\s*\^?\s*-?\d+\b")),
    ProtectRule("number", re.compile(r"\b\d+\.\d+\b"), min_len=4),
    # --- 下划线标识符 / 函数调用 / 类名 ---
    ProtectRule("identifier", re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b")),
    ProtectRule("func_call", re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\([^()\n]{0,80}\)")),
    # --- 希腊字母与数学符号 ---
    ProtectRule(
        "symbol",
        re.compile(
            r"[\u03b1-\u03c9\u0391-\u03a9\u2200-\u22ff\u2a00-\u2aff\u00b1\u00d7\u00f7\u221e\u2264\u2265\u2260\u2248]"
        ),
    ),
)


@dataclass
class ProtectionResult:
    """保护结果：被替换后的文本 + 可还原的占位表。"""

    text: str
    placeholders: "OrderedDict[str, str]" = field(default_factory=OrderedDict)

    @property
    def count(self) -> int:
        return len(self.placeholders)

    @property
    def had_protection(self) -> bool:
        return bool(self.placeholders)


LAYOUT_FORMULA = re.compile(r"\[\[F(\d+)\]\]")


def protect_non_translatable(text: str, *, enabled: bool = True, layout: bool = False) -> ProtectionResult:
    """把公式、代码、引用编号、标识符等替换为占位符。

    返回的 `placeholders` 以占位符为键、原文为值，供翻译后还原。
    """
    if not text:
        return ProtectionResult(text="", placeholders=OrderedDict())
    if not enabled:
        return ProtectionResult(text=text, placeholders=OrderedDict())

    placeholders: "OrderedDict[str, str]" = OrderedDict()
    counter = 0
    working_text = text

    rules = (ProtectRule("layout_formula", LAYOUT_FORMULA), *PROTECT_RULES) if layout else PROTECT_RULES
    for rule in rules:
        def _replace(match: re.Match[str], _rule: ProtectRule = rule) -> str:
            nonlocal counter
            original = match.group(0)
            # 过短的命中不予保护，避免把译文变成一堆占位符
            if len(original) < _rule.min_len:
                return original
            # A later rule can enclose an earlier protected formula, e.g. f($x$).
            # Store its actual source, never another token inside a token.
            enclosed = list(_SENTINEL_LOOSE_RE.finditer(original))
            original = _SENTINEL_LOOSE_RE.sub(
                lambda item: placeholders.get(make_sentinel(int(item.group(1))), item.group(0)),
                original,
            )
            for item in enclosed:
                placeholders.pop(make_sentinel(int(item.group(1))), None)
            counter += 1
            key = make_sentinel(counter)
            placeholders[key] = original
            return key

        working_text = rule.pattern.sub(_replace, working_text)

    return ProtectionResult(text=working_text, placeholders=placeholders)


def restore_protected(
    text: str, placeholders: "OrderedDict[str, str] | dict[str, str]"
) -> str:
    """把占位符还原为原文。

    容错处理：
    - 模型可能把哨兵写成带空格/换行的形式，这里做宽松匹配。
    - 未被对应的残留哨兵会被清理，避免出现在最终译文里。
    """
    if not text:
        return ""
    if not placeholders:
        return _strip_orphan_sentinels(text)

    # One substitution pass prevents restored source content being interpreted again.
    result = _SENTINEL_LOOSE_RE.sub(
        lambda match: placeholders.get(make_sentinel(int(match.group(1))), ""), text
    )
    return _strip_orphan_sentinels(result)


def validate_protected(raw: str, restored: str, protection: ProtectionResult) -> bool:
    """Do not guess from bare numbers; reject lost references before caching success."""
    for token in _SENTINEL_LOOSE_RE.finditer(raw):
        if make_sentinel(int(token.group(1))) not in protection.placeholders:
            return False
    remainder = _SENTINEL_LOOSE_RE.sub("", raw)
    if _SENT_OPEN in remainder:
        return False
    from collections import Counter
    for original, required in Counter(protection.placeholders.values()).items():
        if restored.count(original) < required:
            return False
    return True


def _strip_orphan_sentinels(text: str) -> str:
    """清理模型编造或未能对应的哨兵残留。"""
    cleaned = _SENTINEL_RE.sub("", text)
    cleaned = _SENTINEL_LOOSE_RE.sub("", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def restore_partial(
    buffer: str,
    placeholders: "OrderedDict[str, str] | dict[str, str]",
    *,
    flush: bool = False,
) -> tuple[str, str]:
    """Restore complete tokens only, retaining every possible split prefix.

    Never infer a token from an unfinished numeric prefix: token 1 can become 12.
    The caller validates the full final result before marking success or caching.
    """
    if not buffer:
        return "", ""

    text = _SENTINEL_LOOSE_RE.sub(
        lambda match: placeholders.get(make_sentinel(int(match.group(1))), ""),
        buffer,
    )
    open_index = text.rfind(_SENT_OPEN)
    if open_index != -1:
        return (text[:open_index], "" if flush else text[open_index:])

    if not flush:
        # A chunk may end halfway through the opening marker, e.g. "[[KE".
        for length in range(min(len(text), len(_SENT_OPEN) - 1), 0, -1):
            if text.endswith(_SENT_OPEN[:length]):
                return text[:-length], text[-length:]
    return text, ""


def collect_invariants(text: str) -> dict[str, list[str]]:
    """提取原文中必须原样保留的「不变量」，用于译文校验。

    返回例如 {"numbers": [...], "citations": [...], "symbols": [...]}。
    """
    invariants: dict[str, list[str]] = {}
    for rule in PROTECT_RULES:
        if rule.kind in {"symbol"}:
            continue
        found = rule.pattern.findall(text)
        values: list[str] = []
        for item in found:
            if isinstance(item, tuple):
                item = next((p for p in item if p), "")
            item = item.strip()
            if item and len(item) >= rule.min_len:
                values.append(item)
        if values:
            invariants.setdefault(rule.kind, []).extend(values)
    return invariants
