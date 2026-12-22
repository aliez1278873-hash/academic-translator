"""运行配置。

所有配置均通过环境变量 / .env 文件注入。
**API Key 只存在于服务端**：本模块读取 DEEPSEEK_API_KEY，但绝不将其
序列化到任何返回给前端的响应中，也绝不写入日志。
"""

from __future__ import annotations

import os
import hashlib
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

try:  # python-dotenv 是可选增强：缺失时直接读环境变量
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - 仅在未安装 dotenv 时触发
    load_dotenv = None  # type: ignore[assignment]

# 版本号参与缓存 key，修改 Prompt 后必须提升该版本，否则旧缓存会被复用。
PROMPT_VERSION = "academic-v3"

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_PROJECT_DIR = _BACKEND_DIR.parent


def _load_env_files() -> None:
    """显式进程环境优先，其后按源码位置查找配置。"""
    if load_dotenv is None:
        return
    directories = [_BACKEND_DIR, _PROJECT_DIR]
    if _PROJECT_DIR.name == "academic-translator" and _BACKEND_DIR.name == "backend":
        directories.insert(0, _PROJECT_DIR.parent)
    for directory in directories:
        candidate = directory / ".env"
        if candidate.is_file():
            load_dotenv(candidate, override=False)


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


def _env_float(name: str, default: float) -> float:
    raw = _env_str(name, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = _env_str(name, "")
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = _env_str(name, "").lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on", "y"}


@dataclass(frozen=True)
class Settings:
    """不可变运行配置。"""

    # ---------- DeepSeek ----------
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    # 翻译场景下思考模式会显著增加首字延迟，默认关闭以保证响应速度。
    deepseek_thinking: bool = False
    deepseek_temperature: float = 1.3

    # ---------- 请求限制 ----------
    request_timeout: float = 90.0
    connect_timeout: float = 10.0
    # 单次可翻译的最大字符数（原文 + 上下文）
    max_text_chars: int = 20000
    # 单次选中的原文上限
    max_selected_chars: int = 8000
    # 单侧上下文上限
    max_context_chars: int = 600
    # 输出 token 上限（防止超长生成与费用失控）
    max_output_tokens: int = 8192

    # ---------- 频率限制（滑动窗口）----------
    rate_limit_per_minute: int = 30
    rate_limit_burst: int = 8

    # ---------- 缓存 ----------
    cache_max_entries: int = 2048
    cache_ttl_seconds: int = 86400

    # ---------- CORS ----------
    cors_origins: tuple[str, ...] = field(
        default=(
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        )
    )

    @property
    def has_env_api_key(self) -> bool:
        return bool(self.deepseek_api_key.strip())

    @property
    def translation_profile(self) -> str:
        """Public, credential-free identity for settings that affect translation."""
        profile = {
            "prompt": PROMPT_VERSION,
            "base_url": self.deepseek_base_url,
            "model": self.deepseek_model,
            "thinking": self.deepseek_thinking,
            "temperature": self.deepseek_temperature,
            "max_output_tokens": self.max_output_tokens,
        }
        return hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()[:24]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """读取并缓存配置。测试中可通过 get_settings.cache_clear() 重置。"""
    _load_env_files()

    origins_raw = _env_str(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:4173,http://127.0.0.1:4173",
    )
    origins = tuple(o.strip() for o in origins_raw.split(",") if o.strip())

    return Settings(
        deepseek_api_key=_env_str("DEEPSEEK_API_KEY", ""),
        deepseek_base_url=_env_str(
            "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
        ).rstrip("/"),
        deepseek_model=_env_str("DEEPSEEK_MODEL", "deepseek-flash"),
        deepseek_thinking=_env_bool("DEEPSEEK_THINKING", False),
        deepseek_temperature=_env_float("DEEPSEEK_TEMPERATURE", 1.3),
        request_timeout=_env_float("REQUEST_TIMEOUT", 90.0),
        connect_timeout=_env_float("CONNECT_TIMEOUT", 10.0),
        max_text_chars=_env_int("MAX_TEXT_CHARS", 20000),
        max_selected_chars=_env_int("MAX_SELECTED_CHARS", 8000),
        max_context_chars=_env_int("MAX_CONTEXT_CHARS", 600),
        max_output_tokens=_env_int("MAX_OUTPUT_TOKENS", 8192),
        rate_limit_per_minute=_env_int("RATE_LIMIT_PER_MINUTE", 30),
        rate_limit_burst=_env_int("RATE_LIMIT_BURST", 8),
        cache_max_entries=_env_int("CACHE_MAX_ENTRIES", 2048),
        cache_ttl_seconds=_env_int("CACHE_TTL_SECONDS", 86400),
        cors_origins=origins,
    )
