"""翻译编排服务。

把「参数校验 → 文本清洗 → 公式保护 → 缓存查询 → 调用 DeepSeek → 还原占位符
→ 写回缓存」串成一条链路，供 API 层、流式接口与测试共用。

这样做的价值：翻译逻辑与 HTTP 层解耦（符合「翻译逻辑与 UI 解耦」的要求），
并且流式/非流式两条路径共享完全相同的校验与缓存语义。
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, Literal

from app.config import PROMPT_VERSION, Settings, get_settings
from app.errors import AppError, ErrorCode
from app.services import local_engine
from app.services.cache import make_cache_key, translation_cache
from app.services.deepseek_client import DeepSeekClient
from app.utils.text import (
    ProtectionResult,
    LAYOUT_FORMULA,
    clean_extracted_text,
    protect_non_translatable,
    restore_protected,
    restore_partial,
    validate_protected,
)


@dataclass
class TranslationInput:
    """已归一化的翻译输入。"""

    text: str
    context_before: str = ""
    context_after: str = ""
    extra_instruction: str = ""
    bypass_cache: bool = False
    protect_formulas: bool = True
    engine: Literal["api", "local"] = "api"
    layout: bool = False


@dataclass
class TranslationOutcome:
    translation: str
    engine: Literal["api", "local"] = "api"
    fallback_reason: str = ""
    cached: bool = False
    model: str = ""
    prompt_version: str = PROMPT_VERSION
    translation_profile: str = ""
    duration_ms: int = 0
    usage: dict[str, int] = field(default_factory=dict)
    protected_count: int = 0
    char_count: int = 0


class TranslationService:
    def __init__(
        self,
        settings: Settings | None = None,
        client: DeepSeekClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client or DeepSeekClient(self._settings)

    # ------------------------------------------------------------------
    # 校验与归一化
    # ------------------------------------------------------------------

    def normalize(self, payload: TranslationInput) -> TranslationInput:
        """清洗并校验输入，超限直接抛 AppError。"""
        cfg = self._settings

        text = clean_extracted_text(payload.text)
        if not text:
            raise AppError(ErrorCode.EMPTY_TEXT, "text empty after cleaning")

        if len(text) > cfg.max_selected_chars:
            raise AppError(
                ErrorCode.TEXT_TOO_LONG,
                f"selected text {len(text)} > {cfg.max_selected_chars}",
            )

        # 上下文按配置截断，只取「靠近选段」的部分，避免无意义 token 消耗
        context_before = clean_extracted_text(payload.context_before)
        context_after = clean_extracted_text(payload.context_after)
        if context_before:
            context_before = context_before[-cfg.max_context_chars :]
        if context_after:
            context_after = context_after[: cfg.max_context_chars]

        total = len(text) + len(context_before) + len(context_after)
        if total > cfg.max_text_chars:
            raise AppError(
                ErrorCode.TEXT_TOO_LONG,
                f"total payload {total} > {cfg.max_text_chars}",
            )

        return TranslationInput(
            text=text,
            engine=payload.engine,
            context_before=context_before,
            context_after=context_after,
            extra_instruction=payload.extra_instruction.strip()[:1000],
            bypass_cache=payload.bypass_cache,
            protect_formulas=payload.protect_formulas,
            layout=payload.layout,
        )

    def build_cache_key(self, data: TranslationInput, protected_text: str, *, local: bool = False) -> str:
        """缓存键包含翻译输入、Prompt 版本和模型。"""
        return make_cache_key(
            data.text,
            protected_text,
            data.context_before,
            data.context_after,
            data.extra_instruction,
            PROMPT_VERSION,
            local_engine.LOCAL_MODEL if local else self._settings.deepseek_model,
            local_engine.LOCAL_PROFILE if local else self._settings.translation_profile,
            "layout-v1" if data.layout else ("protect" if data.protect_formulas else "raw"),
        )


    async def translate(self, payload: TranslationInput) -> TranslationOutcome:
        meta = {}
        async with aclosing(self._translate_events(payload, stream=False)) as events:
            async for item in events:
                if item["event"] == "meta":
                    meta = item["data"]
                elif item["event"] == "done":
                    return TranslationOutcome(**meta, **item["data"])
        raise AppError(ErrorCode.BAD_RESPONSE, "missing translation result")

    def translate_stream(self, payload: TranslationInput) -> AsyncIterator[dict[str, Any]]:
        return self._translate_events(payload, stream=True)

    async def _translate_events(self, payload: TranslationInput, *, stream: bool) -> AsyncIterator[dict[str, Any]]:
        started = time.perf_counter()
        data = self.normalize(payload)
        protection = protect_non_translatable(data.text, enabled=data.protect_formulas, layout=data.layout)
        fallback_reason = ""
        if data.engine == "api":
            try:
                async with aclosing(self._run_engine(data, protection, started, "api", stream=stream)) as events:
                    async for event in events:
                        yield event
                return
            except AppError as exc:
                if exc.code not in (ErrorCode.NETWORK_ERROR, ErrorCode.UPSTREAM_TIMEOUT):
                    raise
                fallback_reason = exc.code.value
                if not local_engine.local_model_available():
                    exc.user_message += " 本地备用模型也未就绪。"
                    raise
        async with aclosing(self._run_engine(data, protection, started, "local", stream=stream, fallback_reason=fallback_reason)) as events:
            async for event in events:
                yield event

    async def _run_engine(
        self, data: TranslationInput, protection: ProtectionResult, started: float,
        engine: Literal["api", "local"], *, stream: bool, fallback_reason: str = "",
    ) -> AsyncIterator[dict[str, Any]]:
        local = engine == "local"
        key = self.build_cache_key(data, protection.text, local=local)
        hit = None if data.bypass_cache else translation_cache.get(key)
        yield {
            "event": "meta",
            "data": {
                "model": local_engine.LOCAL_MODEL if local else self._settings.deepseek_model,
                "engine": engine,
                "fallback_reason": fallback_reason,
                "prompt_version": PROMPT_VERSION,
                "translation_profile": local_engine.LOCAL_PROFILE if local else self._settings.translation_profile,
                "cached": hit is not None,
                "protected_count": protection.count,
                "char_count": len(data.text),
            },
        }
        usage = {}
        if hit is not None:
            translation = hit
            if stream:
                yield {"event": "chunk", "data": {"text": translation}}
        else:
            kwargs = dict(context_before=data.context_before, context_after=data.context_after,
                          extra_instruction=data.extra_instruction)
            if local:
                raw = await local_engine.translate_local(protection.text)
            elif not stream:
                raw, usage = await self._client.translate(protection.text, **kwargs)
            else:
                pieces = []
                pending = ""
                async with aclosing(self._client.translate_stream(protection.text, **kwargs)) as stream_events:
                    async for delta, chunk_usage in stream_events:
                        if chunk_usage:
                            usage = chunk_usage
                        if delta:
                            pieces.append(delta)
                            safe, pending = restore_partial(pending + delta, protection.placeholders)
                            if safe:
                                yield {"event": "chunk", "data": {"text": safe}}
                tail, _ = restore_partial(pending, protection.placeholders, flush=True)
                if tail:
                    yield {"event": "chunk", "data": {"text": tail}}
                raw = "".join(pieces)

            translation = restore_protected(raw, protection.placeholders)
            if data.layout and (Counter(LAYOUT_FORMULA.findall(translation)) != Counter(LAYOUT_FORMULA.findall(data.text))
                                or "[[F" in LAYOUT_FORMULA.sub("", translation)):
                raise AppError(ErrorCode.BAD_RESPONSE, "公式标识有遗漏、重复或损坏")
            if not validate_protected(raw, translation, protection):
                error = AppError(ErrorCode.BAD_RESPONSE, "protected content changed or missing")
                error.user_message = "译文未完整保留图号、公式或引用，已停止显示和缓存。请点击重新翻译。"
                raise error
            if not translation.strip():
                raise AppError(ErrorCode.BAD_RESPONSE, "empty translation after restore")
            translation_cache.set(key, translation)
            if local and stream:
                yield {"event": "chunk", "data": {"text": translation}}
        yield {
            "event": "done",
            "data": {"translation": translation, "duration_ms": int((time.perf_counter() - started) * 1000), "usage": usage},
        }


translation_service = TranslationService()
