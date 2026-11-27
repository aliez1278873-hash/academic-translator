"""翻译接口：流式与非流式。

频率限制在路由层实施，保证无论流式还是非流式都受同一套策略约束。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.config import PROMPT_VERSION, get_settings
from app.errors import AppError, ErrorCode
from app.models.schemas import (
    TranslateRequest,
    TranslateResponse,
    TranslationUsage,
)
from app.services.deepseek_client import DeepSeekClient
from app.services.rate_limit import ConcurrencyGuard, SlidingWindowLimiter
from app.services.translation_service import (
    TranslationInput,
    TranslationService,
)
from app.utils.text import summarize_for_log

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/translate", tags=["translate"])

_settings = get_settings()

#: 每分钟请求上限（突发限制为每分钟上限的一个较小比例）
_rate_limiter = SlidingWindowLimiter(_settings.rate_limit_per_minute, 60.0)
_burst_limiter = SlidingWindowLimiter(
    max(2, _settings.rate_limit_burst), 10.0
)
#: 同时在途的翻译请求上限，避免一次选中大量文本时并发打满上游
_concurrency = ConcurrencyGuard(limit=4)


def _to_input(payload: TranslateRequest) -> TranslationInput:
    return TranslationInput(
        text=payload.text,
        engine=payload.engine,
        context_before=payload.context_before,
        context_after=payload.context_after,
        doc_name=payload.doc_name,
        page_number=payload.page_number,
        extra_instruction=payload.extra_instruction,
        bypass_cache=payload.bypass_cache,
        protect_formulas=payload.protect_formulas,
    )


async def enforce_rate_limit(_request: Request) -> None:
    """依赖项：双层滑动窗口限流。"""
    allowed, wait = _burst_limiter.check()
    if not allowed:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"burst limit exceeded, retry in {wait:.1f}s",
            retryable=True,
        )
    allowed, wait = _rate_limiter.check()
    if not allowed:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            f"per-minute limit exceeded, retry in {wait:.1f}s",
            retryable=True,
        )


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post(
    "",
    response_model=TranslateResponse,
    dependencies=[Depends(enforce_rate_limit)],
    summary="非流式翻译",
)
async def translate(payload: TranslateRequest) -> TranslateResponse:
    service = TranslationService(settings=_settings, client=DeepSeekClient(_settings, timeout=payload.api_timeout_seconds))
    outcome = await service.translate(_to_input(payload))
    logger.info(
        "translate ok cached=%s chars=%d protected=%d ms=%d text=%r",
        outcome.cached,
        outcome.char_count,
        outcome.protected_count,
        outcome.duration_ms,
        summarize_for_log(payload.text),
    )
    return TranslateResponse(
        translation=outcome.translation,
        cached=outcome.cached,
        model=outcome.model,
        engine=outcome.engine,
        fallback_reason=outcome.fallback_reason,
        prompt_version=PROMPT_VERSION,
        translation_profile=outcome.translation_profile,
        duration_ms=outcome.duration_ms,
        usage=TranslationUsage(**outcome.usage) if outcome.usage else TranslationUsage(),
        protected_count=outcome.protected_count,
        char_count=outcome.char_count,
    )


@router.post(
    "/stream",
    dependencies=[Depends(enforce_rate_limit)],
    summary="流式翻译（SSE）",
    response_class=StreamingResponse,
)
async def translate_stream(payload: TranslateRequest) -> StreamingResponse:
    """SSE 流式翻译。

    事件序列：``meta`` → ``chunk``* → ``done``；任何失败以 ``error`` 事件收尾，
    HTTP 状态码仍为 200（因为响应头已经发出），前端依据 ``error`` 事件处理。
    """
    if not _concurrency.acquire():
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "too many concurrent translations",
            retryable=True,
        )

    async def event_source() -> AsyncIterator[str]:
        try:
            service = TranslationService(
                settings=_settings, client=DeepSeekClient(_settings, timeout=payload.api_timeout_seconds)
            )
            async for item in service.translate_stream(_to_input(payload)):
                yield _sse(item["event"], item["data"])
        except AppError as exc:
            logger.info(
                "translate stream failed code=%s detail=%s", exc.code.value, exc.detail
            )
            yield _sse("error", exc.to_payload())
        except Exception as exc:  # noqa: BLE001 - 兜底，避免连接被硬断开
            logger.exception("translate stream unexpected error: %s", type(exc).__name__)
            yield _sse("error", AppError(ErrorCode.INTERNAL_ERROR).to_payload())
        finally:
            _concurrency.release()

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            # 关闭 Nginx 等反代的缓冲，保证增量即时到达
            "X-Accel-Buffering": "no",
        },
    )


# 供测试重置限流状态
def reset_rate_limiters() -> None:
    _rate_limiter.reset()
    _burst_limiter.reset()
