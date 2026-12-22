"""统一错误模型。

原则：**对外只暴露用户能看懂的中文提示**，底层异常堆栈只记录在服务端日志中。
每个错误都带一个稳定的 `code`，便于前端做分支处理（例如提示去配置 Key）。
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    # ---- 配置 / 鉴权 ----
    API_KEY_MISSING = "api_key_missing"
    API_KEY_INVALID = "api_key_invalid"
    INSUFFICIENT_BALANCE = "insufficient_balance"

    # ---- 请求参数 ----
    INVALID_REQUEST = "invalid_request"
    TEXT_TOO_LONG = "text_too_long"
    EMPTY_TEXT = "empty_text"

    # ---- 限流 ----
    RATE_LIMITED = "rate_limited"

    # ---- 网络 / 上游 ----
    UPSTREAM_TIMEOUT = "upstream_timeout"
    NETWORK_ERROR = "network_error"
    UPSTREAM_ERROR = "upstream_error"
    UPSTREAM_OVERLOADED = "upstream_overloaded"
    TOKEN_LIMIT = "token_limit"
    BAD_RESPONSE = "bad_response"
    CANCELLED = "cancelled"

    # ---- 内部 ----
    LOCAL_MODEL_UNAVAILABLE = "local_model_unavailable"
    INTERNAL_ERROR = "internal_error"


#: code -> (HTTP 状态码, 面向用户的中文提示, 是否值得重试)
ERROR_CATALOG: dict[ErrorCode, tuple[int, str, bool]] = {
    ErrorCode.API_KEY_MISSING: (
        400,
        "尚未配置 DeepSeek API Key。请点击右上角「设置」填写，或在项目根目录的 .env 中设置 DEEPSEEK_API_KEY。",
        False,
    ),
    ErrorCode.API_KEY_INVALID: (
        401,
        "DeepSeek API Key 无效或已失效，请在「设置」中检查后重新保存。",
        False,
    ),
    ErrorCode.INSUFFICIENT_BALANCE: (
        402,
        "DeepSeek 账户余额不足，请前往 platform.deepseek.com 充值后重试。",
        False,
    ),
    ErrorCode.INVALID_REQUEST: (
        400,
        "请求参数不合法，请检查待翻译文本后重试。",
        False,
    ),
    ErrorCode.TEXT_TOO_LONG: (
        400,
        "待翻译文本过长，请缩短选中范围或分段翻译。",
        False,
    ),
    ErrorCode.EMPTY_TEXT: (
        400,
        "没有检测到可翻译的文本内容。",
        False,
    ),
    ErrorCode.RATE_LIMITED: (
        429,
        "请求过于频繁，已触发本地限流。请稍候几秒再试。",
        True,
    ),
    ErrorCode.UPSTREAM_TIMEOUT: (
        504,
        "翻译请求超时。可能是文本较长或网络较慢，请重试或缩短文本。",
        True,
    ),
    ErrorCode.NETWORK_ERROR: (
        502,
        "无法连接 DeepSeek 服务，请检查本机网络或代理设置后重试。",
        True,
    ),
    ErrorCode.UPSTREAM_ERROR: (
        502,
        "DeepSeek 服务返回错误，请稍后重试。",
        True,
    ),
    ErrorCode.UPSTREAM_OVERLOADED: (
        503,
        "DeepSeek 服务当前负载过高，请稍后重试。",
        True,
    ),
    ErrorCode.TOKEN_LIMIT: (
        413,
        "译文达到模型输出上限，结果未完成。请缩短选中范围后分段翻译。",
        False,
    ),
    ErrorCode.BAD_RESPONSE: (
        502,
        "DeepSeek 返回的数据格式异常，请重试。若持续出现请检查所选模型名称。",
        True,
    ),
    ErrorCode.CANCELLED: (
        499,
        "请求已取消。",
        False,
    ),
    ErrorCode.LOCAL_MODEL_UNAVAILABLE: (503, "本地翻译模型未能加载，请重新安装含模型的桌面版，或在设置中选择 API 翻译。", False),
    ErrorCode.INTERNAL_ERROR: (
        500,
        "服务端发生内部错误，请查看后端日志了解详情。",
        True,
    ),
}


class AppError(Exception):
    """业务异常。`detail` 仅用于服务端日志，不会返回给前端。"""

    def __init__(
        self,
        code: ErrorCode,
        detail: str = "",
        *,
        retryable: bool | None = None,
    ) -> None:
        self.code = code
        self.detail = detail
        status, message, default_retryable = ERROR_CATALOG[code]
        self.status_code = status
        self.user_message = message
        self.retryable = default_retryable if retryable is None else retryable
        super().__init__(f"{code.value}: {detail or message}")

    def to_payload(self) -> dict[str, Any]:
        """生成返回给前端的错误体（不含任何底层细节）。"""
        return {
            "code": self.code.value,
            "message": self.user_message,
            "retryable": self.retryable,
        }


def map_upstream_status(status: int, detail: str = "") -> AppError:
    """把 DeepSeek 的 HTTP 状态码映射为统一错误。"""
    if status in (407, 502):
        return AppError(ErrorCode.NETWORK_ERROR, detail)
    if status in (408, 504):
        return AppError(ErrorCode.UPSTREAM_TIMEOUT, detail)
    if status == 400:
        return AppError(ErrorCode.INVALID_REQUEST, detail)
    if status == 401:
        return AppError(ErrorCode.API_KEY_INVALID, detail)
    if status == 402:
        return AppError(ErrorCode.INSUFFICIENT_BALANCE, detail)
    if status == 422:
        return AppError(ErrorCode.INVALID_REQUEST, detail)
    if status == 429:
        return AppError(ErrorCode.RATE_LIMITED, detail, retryable=True)
    if status == 503:
        return AppError(ErrorCode.UPSTREAM_OVERLOADED, detail)
    if 500 <= status < 600:
        return AppError(ErrorCode.UPSTREAM_ERROR, detail)
    return AppError(ErrorCode.UPSTREAM_ERROR, f"HTTP {status} {detail}")
