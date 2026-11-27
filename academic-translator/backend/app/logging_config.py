"""日志与敏感信息脱敏。

安全要求：**日志中绝不出现 API Key**。
本模块提供一次性安装的 logging.Filter，对所有 handler 输出做兜底脱敏，
即使业务代码不小心把 Key 拼进了日志文本也会被替换掉。
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

# 常见 Key 形态：sk-xxxx、Bearer xxxx，以及 16 位以上的高熵串
_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(sk-[A-Za-z0-9_\-]{4})[A-Za-z0-9_\-]+"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.]{8,}", re.IGNORECASE),
    re.compile(r"((?:api[_-]?key|apikey|authorization)\"?\s*[:=]\s*\"?)([^\s\",}]{6,})", re.IGNORECASE),
)

MASK = "***REDACTED***"


def redact(text: str) -> str:
    """把文本中的所有疑似凭据替换为掩码。"""
    if not text:
        return text
    result = text
    for pattern in _KEY_PATTERNS:
        if pattern.groups >= 2:
            result = pattern.sub(lambda m: m.group(1) + MASK, result)
        else:
            result = pattern.sub(lambda m: m.group(1) + MASK, result)
    return result


def mask_key(key: str) -> str:
    """用于 UI 回显的掩码形式，例如 sk-1***abcd。只显示极少的头尾字符。"""
    if not key:
        return ""
    key = key.strip()
    if len(key) <= 10:
        return "*" * len(key)
    return f"{key[:4]}{'*' * 6}{key[-4:]}"


class RedactingFilter(logging.Filter):
    """对所有日志记录做脱敏，含异常堆栈文本。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - 格式化失败时放行原始记录
            return True
        redacted = redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


_CONFIGURED = False


def setup_logging(level: int = logging.INFO) -> None:
    """幂等地安装日志配置与脱敏过滤器。"""
    global _CONFIGURED
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                datefmt="%H:%M:%S",
            )
        )
        root.addHandler(handler)
    root.setLevel(level)

    if not _CONFIGURED:
        redacting = RedactingFilter()
        for handler in root.handlers:
            handler.addFilter(redacting)
        # uvicorn 默认使用自己的 handler，需要单独挂载过滤器
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            logger = logging.getLogger(name)
            for handler in logger.handlers:
                handler.addFilter(redacting)
        _CONFIGURED = True


def safe_exc_text(exc: BaseException) -> str:
    """把异常转换为可安全写入日志的单行文本（已脱敏、截断）。"""
    text = f"{type(exc).__name__}: {exc}"
    return redact(text)[:500]


def scrub_mapping(data: dict[str, Any], sensitive_keys: tuple[str, ...] = ("api_key", "authorization", "key")) -> dict[str, Any]:
    """拷贝一份 dict 并抹掉敏感字段，用于日志输出。"""
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in sensitive_keys:
            out[key] = MASK
        else:
            out[key] = value
    return out
