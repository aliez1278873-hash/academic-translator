"""健康检查与运行状态。"""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.config import PROMPT_VERSION, get_settings
from app.models.schemas import (
    CacheStats,
    HealthResponse,
    LimitsInfo,
    StatusResponse,
)
from app.services import local_engine
from app.services.cache import translation_cache
from app.services.key_store import api_key_store

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse, summary="存活探针")
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)


@router.get("/status", response_model=StatusResponse, summary="服务与 API 连接状态")
async def status() -> StatusResponse:
    """底部状态栏数据源。只返回 Key 的配置情况，不返回 Key 本身。"""
    settings = get_settings()
    cache_stats = translation_cache.stats()
    return StatusResponse(
        status="ok",
        version=__version__,
        api_key_configured=api_key_store.is_configured(),
        api_key_source=api_key_store.source(),
        model=settings.deepseek_model,
        base_url=settings.deepseek_base_url,
        thinking=settings.deepseek_thinking,
        prompt_version=PROMPT_VERSION,
        translation_profile=settings.translation_profile,
        local_model=local_engine.LOCAL_MODEL,
        local_profile=local_engine.LOCAL_PROFILE,
        local_available=local_engine.local_model_available(),
        limits=LimitsInfo(
            max_selected_chars=settings.max_selected_chars,
            max_text_chars=settings.max_text_chars,
            max_context_chars=settings.max_context_chars,
            rate_limit_per_minute=settings.rate_limit_per_minute,
            max_output_tokens=settings.max_output_tokens,
        ),
        cache=CacheStats(**cache_stats),
    )


@router.get("/meta/prompt", summary="当前 Prompt 版本")
async def prompt_meta() -> dict[str, str]:
    return {"prompt_version": PROMPT_VERSION}
