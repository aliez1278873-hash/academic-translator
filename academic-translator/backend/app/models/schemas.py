"""API 数据模型（Pydantic v2）。

所有请求/响应都走这里定义的类型，保证 前端 TypeScript 类型 ↔ 后端模型 一一对应。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    """统一基类：拒绝未知字段，避免前端拼错参数时静默失败。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


# ---------------------------------------------------------------------------
# 翻译
# ---------------------------------------------------------------------------


class TranslateRequest(StrictModel):
    """翻译请求。

    - `text`：待翻译的选中文本（必填）。
    - `context_before` / `context_after`：仅为消解歧义而提供的上下文，不会单独翻译。
    - `doc_name` / `page_number`：兼容旧客户端，翻译时忽略。
    """

    engine: Literal["api", "local"] = "api"
    api_timeout_seconds: float | None = Field(default=None, ge=1, le=600)
    text: str = Field(min_length=1, description="待翻译文本")
    context_before: str = Field(default="", description="前文上下文（可选）")
    context_after: str = Field(default="", description="后文上下文（可选）")
    doc_name: str = Field(default="", max_length=300, description="文献名称（可选）")
    page_number: int | None = Field(default=None, ge=1, le=100000, description="页码（可选）")
    source: str = Field(default="manual", pattern="^(pdf|manual|history|retry)$")
    extra_instruction: str = Field(default="", max_length=1000, description="额外翻译要求")
    bypass_cache: bool = Field(default=False, description="强制忽略缓存重新翻译")
    protect_formulas: bool = Field(default=True, description="是否启用公式/代码保护")

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("text 不能为空")
        return value


class LayoutBlockRequest(TranslateRequest):
    @field_validator("text")
    @classmethod
    def _unique_formula_ids(cls, text: str) -> str:
        from app.utils.text import LAYOUT_FORMULA
        ids = LAYOUT_FORMULA.findall(text)
        if len(ids) != len(set(ids)) or "[[F" in LAYOUT_FORMULA.sub("", text):
            raise ValueError("公式标识必须完整且唯一")
        return text


class TranslationUsage(StrictModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0


class TranslateResponse(StrictModel):
    """非流式翻译响应。"""

    translation: str
    engine: Literal["api", "local"] = "api"
    fallback_reason: str = ""
    cached: bool = False
    model: str = ""
    prompt_version: str = ""
    translation_profile: str = ""
    duration_ms: int = 0
    usage: TranslationUsage = Field(default_factory=TranslationUsage)
    protected_count: int = 0
    char_count: int = 0


# ---------------------------------------------------------------------------
class LayoutBlockResponse(TranslateResponse):
    # Strings are translated prose. Integers reference a local formula crop.
    parts: list[str | int]


# API Key
# ---------------------------------------------------------------------------


class ApiKeyRequest(StrictModel):
    api_key: str = Field(min_length=1, max_length=400)
    #: 是否加密保存到磁盘。True（默认）= 重启后自动读取，无需重新填写。
    persist: bool = Field(default=True, description="是否加密保存到磁盘")

    @field_validator("api_key")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("API Key 不能为空")
        return value.strip()


class ApiKeyStatus(StrictModel):
    """Key 状态。**只返回掩码与来源，绝不返回明文。**"""

    configured: bool
    masked: str = ""
    #: env（环境变量）| saved（已加密保存到磁盘）| runtime（仅本次运行）| none
    source: str = "none"
    model: str = ""
    base_url: str = ""
    thinking: bool = False
    env_var_available: bool = False
    #: 是否已加密保存到磁盘（重启后仍可用）
    persisted: bool = False
    #: 加密持久化能力是否可用（缺少 cryptography 依赖时为 False）
    persist_available: bool = True
    #: 持久化不可用时的中文原因，可直接展示给用户
    persist_error: str = ""
    #: 删除保存的密钥失败，可重试。
    delete_pending: bool = False
    #: 保存时间（Unix 时间戳）
    saved_at: float | None = None


class ApiKeyVerifyResult(StrictModel):
    valid: bool
    message: str
    model: str = ""
    checked_via: str = ""
    duration_ms: int = 0


# ---------------------------------------------------------------------------
# 元信息
# ---------------------------------------------------------------------------


class LimitsInfo(StrictModel):
    max_selected_chars: int
    max_text_chars: int
    max_context_chars: int
    rate_limit_per_minute: int
    max_output_tokens: int


class CacheStats(StrictModel):
    entries: int = 0
    max_entries: int = 0
    ttl_seconds: int = 0
    hits: int = 0
    misses: int = 0
    evictions: int = 0


class StatusResponse(StrictModel):
    """底部状态栏使用：服务与 API 连接状态。"""

    status: str = "ok"
    version: str
    api_key_configured: bool
    api_key_source: str
    model: str
    base_url: str
    thinking: bool
    prompt_version: str = ""
    translation_profile: str = ""
    local_model: str
    local_profile: str
    local_available: bool
    limits: LimitsInfo
    cache: CacheStats


class HealthResponse(StrictModel):
    status: str = "ok"
    version: str


class ClearCacheResponse(StrictModel):
    cleared: int
    remaining: int = 0


class ErrorResponse(StrictModel):
    code: str
    message: str
    retryable: bool = False
    request_id: str = ""


# ---------------------------------------------------------------------------
# 流式事件负载（供前端 TypeScript 对齐）
# ---------------------------------------------------------------------------


class StreamMetaEvent(StrictModel):
    engine: Literal["api", "local"] = "api"
    fallback_reason: str = ""
    model: str
    prompt_version: str
    translation_profile: str = ""
    cached: bool = False
    protected_count: int = 0
    char_count: int = 0


class StreamChunkEvent(StrictModel):
    text: str


class StreamDoneEvent(StrictModel):
    translation: str
    duration_ms: int
    usage: TranslationUsage = Field(default_factory=TranslationUsage)


class StreamErrorEvent(StrictModel):
    code: str
    message: str
    retryable: bool = False


class CacheKeyRequest(StrictModel):
    """批量查询缓存键是否命中（前端可选：进入页面前预判）。"""

    keys: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _limit(self) -> "CacheKeyRequest":
        return self
