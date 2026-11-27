"""API Key 配置接口。

安全要点：
- 前端可以 **提交** Key，但任何时候都读不回明文；
- 状态接口只返回掩码、来源与持久化状态；
- 校验接口只返回「可用/不可用 + 中文原因」，不会回显 Key；
- 默认把 Key **加密保存到磁盘**（AES-256-GCM），重启后自动解密读取，
  因此不需要每次启动都重新填写。用户也可选择 `persist=false` 仅本次使用。
"""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, Body, Query

from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.models.schemas import (
    ApiKeyRequest,
    ApiKeyStatus,
    ApiKeyVerifyResult,
)
from app.services.deepseek_client import DeepSeekClient
from app.services.key_store import api_key_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["settings"])


def _build_status() -> ApiKeyStatus:
    """组装状态响应（不含任何明文信息）。"""
    settings = get_settings()
    persist_error = api_key_store.persistence_error()

    # 只要存在明确的失败原因（无论来自加密器还是实际写入），
    # 就如实告诉用户「加密保存当前不可用」，避免用户以为已经保存好了。
    persist_available = api_key_store.persistence_available() and not persist_error

    return ApiKeyStatus(
        configured=api_key_store.is_configured(),
        masked=api_key_store.masked(),
        source=api_key_store.source(),
        model=settings.deepseek_model,
        base_url=settings.deepseek_base_url,
        thinking=settings.deepseek_thinking,
        env_var_available=settings.has_env_api_key,
        persisted=api_key_store.is_persisted(),
        persist_available=persist_available,
        persist_error=persist_error,
        saved_at=api_key_store.saved_at(),
    )


@router.get("/api-key", response_model=ApiKeyStatus, summary="查询 API Key 配置状态")
async def get_api_key_status() -> ApiKeyStatus:
    return _build_status()


@router.put("/api-key", response_model=ApiKeyStatus, summary="保存 API Key（加密存服务端）")
async def put_api_key(payload: ApiKeyRequest) -> ApiKeyStatus:
    key = payload.api_key.strip()
    if len(key) < 8:
        raise AppError(
            ErrorCode.API_KEY_INVALID,
            "submitted key shorter than 8 chars",
        )

    saved = api_key_store.set_key(key, persist=payload.persist)

    # 用户要求保存、但加密落盘失败（例如目录不可写、缺少加密依赖）：
    # 关键——不要把 Key 丢掉。降级为「仅本次运行」，让用户立刻能用，
    # 同时在 persist_error 里说明原因，由前端提示用户。
    if payload.persist and not saved:
        reason = api_key_store.persistence_error() or "目标目录不可写"
        logger.warning(
            "API Key 无法加密保存，已降级为仅本次运行；原因：%s", reason
        )
        # 确保至少保留在内存中
        if not api_key_store.is_configured():
            api_key_store.set_key(key, persist=False)

    return _build_status()


@router.delete("/api-key", response_model=ApiKeyStatus, summary="清除 API Key")
async def delete_api_key() -> ApiKeyStatus:
    api_key_store.clear_key()
    return _build_status()


@router.post(
    "/api-key/verify",
    response_model=ApiKeyVerifyResult,
    summary="测试 API Key 是否可用",
)
async def verify_api_key(
    payload: dict[str, Any] | None = Body(default=None),
) -> ApiKeyVerifyResult:
    """验证密钥。

    请求体可带 `api_key` 以「先测试再保存」；不带（或空对象）则测试当前已配置的 Key。
    这里刻意使用宽松的 dict 而非严格模型：未配置任何 Key 时，应返回明确的
    「请先配置 API Key」业务错误，而不是让参数校验先抛出 422。
    """
    raw_key = payload.get("api_key") if isinstance(payload, dict) else None
    candidate = str(raw_key).strip() if raw_key is not None else ""

    if candidate and len(candidate) < 8:
        raise AppError(ErrorCode.API_KEY_INVALID, "submitted key shorter than 8 chars")

    if not candidate and not api_key_store.is_configured():
        raise AppError(ErrorCode.API_KEY_MISSING, "verify without any key")

    started = time.perf_counter()
    client = DeepSeekClient()
    result = await client.verify_key(candidate or None)

    return ApiKeyVerifyResult(
        valid=True,
        message=f"API Key 可用，模型 {result.get('model', '')} 连接正常。",
        model=str(result.get("model", "")),
        checked_via=str(result.get("checked_via", "")),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )


@router.post(
    "/api-key/persist",
    response_model=ApiKeyStatus,
    summary="切换「加密保存到磁盘」（需已配置 Key）",
)
async def toggle_persist(
    persist: bool = Query(..., description="true=加密保存到磁盘，false=仅本次运行"),
) -> ApiKeyStatus:
    """在「已保存到磁盘」与「仅本次运行」之间切换当前 Key 的存储方式。"""
    if get_settings().has_env_api_key:
        raise AppError(
            ErrorCode.INVALID_REQUEST,
            "key comes from env var; persistence toggle not applicable",
        )

    current = api_key_store.get_effective_key()
    if not current:
        raise AppError(ErrorCode.API_KEY_MISSING, "no key to persist")

    saved = api_key_store.set_key(current, persist=persist)
    if persist and not saved:
        # 与 PUT 一致：降级为仅本次运行，而不是让用户彻底无法使用
        logger.warning(
            "切换为「加密保存」失败，已保持仅本次运行；原因：%s",
            api_key_store.persistence_error() or "未知",
        )
        api_key_store.set_key(current, persist=False)
    return _build_status()
