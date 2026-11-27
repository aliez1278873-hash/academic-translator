"""翻译缓存管理接口。"""

from __future__ import annotations

import logging

from fastapi import APIRouter

from app.models.schemas import CacheStats, ClearCacheResponse
from app.services.cache import translation_cache

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/cache", tags=["cache"])


@router.get("", response_model=CacheStats, summary="缓存统计")
async def cache_stats() -> CacheStats:
    return CacheStats(**translation_cache.stats())


@router.delete("", response_model=ClearCacheResponse, summary="清除服务端翻译缓存")
async def clear_cache() -> ClearCacheResponse:
    cleared = translation_cache.clear()
    logger.info("server translation cache cleared: %d entries", cleared)
    return ClearCacheResponse(cleared=cleared, remaining=0)
