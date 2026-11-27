"""服务层测试：缓存（LRU/TTL/键隔离）、限流、Key 仓库、翻译编排校验。"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.errors import AppError, ErrorCode
from app.services.cache import TranslationCache, make_cache_key
from app.services.key_store import api_key_store
from app.services.prompts import SYSTEM_PROMPT, build_messages, build_user_prompt
from app.services.rate_limit import ConcurrencyGuard, SlidingWindowLimiter
from app.services.translation_service import TranslationInput, TranslationService


# ---------------------------------------------------------------------------
# 缓存
# ---------------------------------------------------------------------------


def test_cache_set_get_and_stats():
    cache = TranslationCache(max_entries=10, ttl_seconds=60)
    assert cache.get("missing") is None
    cache.set("k", "v")
    assert cache.get("k") == "v"
    stats = cache.stats()
    assert stats["entries"] == 1
    assert stats["hits"] == 1
    assert stats["misses"] == 1


def test_cache_evicts_least_recently_used():
    cache = TranslationCache(max_entries=2, ttl_seconds=60)
    cache.set("a", "1")
    cache.set("b", "2")
    cache.get("a")  # a 变为最近使用
    cache.set("c", "3")  # 应淘汰 b

    assert cache.get("a") == "1"
    assert cache.get("b") is None
    assert cache.get("c") == "3"


def test_cache_respects_ttl(monkeypatch):
    cache = TranslationCache(max_entries=10, ttl_seconds=1)
    cache.set("k", "v")

    # 把时间推进到过期之后
    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + 5)
    assert cache.get("k") is None


def test_cache_clear_returns_count():
    cache = TranslationCache(max_entries=10, ttl_seconds=60)
    cache.set("a", "1")
    cache.set("b", "2")
    assert cache.clear() == 2
    assert cache.stats()["entries"] == 0


def test_cache_ignores_empty_values():
    cache = TranslationCache(max_entries=10, ttl_seconds=60)
    cache.set("k", "")
    assert cache.get("k") is None


def test_make_cache_key_is_stable_and_field_isolated():
    assert make_cache_key("a", "b") == make_cache_key("a", "b")
    assert make_cache_key("a", "b") != make_cache_key("a", "c")
    # 分隔符必须防止拼接歧义
    assert make_cache_key("ab", "") != make_cache_key("a", "b")


# ---------------------------------------------------------------------------
# 限流
# ---------------------------------------------------------------------------


def test_sliding_window_allows_up_to_limit_then_blocks():
    limiter = SlidingWindowLimiter(max_events=3, window_seconds=60)
    assert [limiter.check()[0] for _ in range(3)] == [True, True, True]
    allowed, wait = limiter.check()
    assert allowed is False
    assert wait > 0


def test_sliding_window_reports_wait_time():
    limiter = SlidingWindowLimiter(max_events=1, window_seconds=0.3)
    assert limiter.check()[0] is True
    allowed, wait = limiter.check()
    assert allowed is False
    assert 0 < wait <= 0.35


def test_sliding_window_reset():
    limiter = SlidingWindowLimiter(max_events=1, window_seconds=60)
    limiter.check()
    assert limiter.check()[0] is False
    limiter.reset()
    assert limiter.check()[0] is True


def test_concurrency_guard_limits_and_releases():
    guard = ConcurrencyGuard(limit=2)
    assert guard.acquire() is True
    assert guard.acquire() is True
    assert guard.acquire() is False
    assert guard.active == 2
    guard.release()
    assert guard.acquire() is True
    guard.release()
    guard.release()
    assert guard.active == 0


# ---------------------------------------------------------------------------
# Key 仓库
# ---------------------------------------------------------------------------


def test_key_store_env_takes_priority_over_saved(monkeypatch):
    """环境变量始终优先于磁盘上保存的 Key（适合 CI / Docker）。"""
    import app.config as config_module

    api_key_store.set_key("sk-saved-key-abcdef")  # 默认会加密落盘
    assert api_key_store.source() == "saved"

    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env-key-123456")
    config_module.get_settings.cache_clear()

    assert api_key_store.source() == "env"
    assert api_key_store.get_effective_key() == "sk-env-key-123456"

    # 移除环境变量后，回到磁盘上保存的 Key
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    config_module.get_settings.cache_clear()
    assert api_key_store.source() == "saved"
    assert api_key_store.get_effective_key() == "sk-saved-key-abcdef"


def test_key_store_runtime_only_when_persist_false():
    """persist=False 时只存内存，来源标记为 runtime。"""
    api_key_store.set_key("sk-memory-only-abcdef", persist=False)
    assert api_key_store.source() == "runtime"
    assert api_key_store.is_persisted() is False
    assert api_key_store.get_effective_key() == "sk-memory-only-abcdef"


def test_key_store_masked_never_reveals_full_key():
    api_key_store.set_key("sk-abcdefghijklmnop")
    masked = api_key_store.masked()
    assert "sk-abcdefghijklmnop" not in masked
    assert masked.startswith("sk-a")
    assert "*" in masked


def test_key_store_masks_short_keys_entirely():
    api_key_store.set_key("short")
    assert api_key_store.masked() == "*****"


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------


def test_system_prompt_covers_all_required_rules():
    """需求第六节列出的 9 条规则都必须在系统 Prompt 中体现。"""
    checks = {
        "准确优先": "准确性高于流畅性" in SYSTEM_PROMPT,
        "专业术语": "术语规范" in SYSTEM_PROMPT,
        "不增删信息": "不随意意译" in SYSTEM_PROMPT,
        "保持公式符号": "数学公式" in SYSTEM_PROMPT and "LaTeX" in SYSTEM_PROMPT,
        "不翻译代码": "函数名" in SYSTEM_PROMPT and "变量名" in SYSTEM_PROMPT,
        "引用与图表编号": "引用编号" in SYSTEM_PROMPT and "Fig. 3" in SYSTEM_PROMPT,
        "模型/数据集名称": "ImageNet" in SYSTEM_PROMPT,
        "一词多义": "消解一词多义" in SYSTEM_PROMPT,
        "术语一致性": "译法一致" in SYSTEM_PROMPT,
        "占位符保护": "占位符" in SYSTEM_PROMPT,
        "只输出译文": "只输出译文本身" in SYSTEM_PROMPT,
    }
    missing = [name for name, ok in checks.items() if not ok]
    assert not missing, f"系统 Prompt 缺少以下要求：{missing}"


def test_user_prompt_omits_absent_context():
    prompt = build_user_prompt("Selected text.")
    assert "Selected text." in prompt
    assert "前文上下文" not in prompt
    assert "后文上下文" not in prompt


def test_user_prompt_includes_location_and_context():
    prompt = build_user_prompt(
        "Selected text.",
        context_before="Before.",
        context_after="After.",
        doc_name="paper.pdf",
        page_number=7,
    )
    assert "paper.pdf" in prompt
    assert "第 7 页" in prompt
    assert "Before." in prompt
    assert "After." in prompt


def test_build_messages_shape():
    messages = build_messages("hello")
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# 翻译编排
# ---------------------------------------------------------------------------


def run(coro):
    return asyncio.run(coro)


class RecordingClient:
    """记录调用的假客户端。"""

    def __init__(self, result="译文"):
        self.calls: list[dict] = []
        self.result = result

    async def translate(self, selected_text, **kwargs):
        self.calls.append({"text": selected_text, **kwargs})
        return self.result, {}

    async def translate_stream(self, selected_text, **kwargs):
        self.calls.append({"text": selected_text, **kwargs})
        yield self.result, None


def test_service_normalizes_and_truncates_context():
    service = TranslationService()
    data = service.normalize(
        TranslationInput(
            text="We pro-\npose a method.",
            context_before="x" * 5000,
            context_after="y" * 5000,
        )
    )
    assert data.text == "We propose a method."
    settings = service._settings
    assert len(data.context_before) == settings.max_context_chars
    assert len(data.context_after) == settings.max_context_chars


def test_service_rejects_empty_text():
    service = TranslationService()
    with pytest.raises(AppError) as excinfo:
        service.normalize(TranslationInput(text="   \n  "))
    assert excinfo.value.code is ErrorCode.EMPTY_TEXT


def test_service_rejects_oversized_selection():
    service = TranslationService()
    settings = service._settings
    with pytest.raises(AppError) as excinfo:
        service.normalize(TranslationInput(text="a" * (settings.max_selected_chars + 1)))
    assert excinfo.value.code is ErrorCode.TEXT_TOO_LONG


def test_service_protects_formulas_before_sending():
    client = RecordingClient("公式 $x^2$ 保持不变。")
    service = TranslationService(client=client)

    outcome = run(service.translate(TranslationInput(text="The formula $x^2$ stays.")))

    sent = client.calls[0]["text"]
    assert "$x^2$" not in sent, "公式必须在发送前被替换为占位符"
    assert outcome.protected_count == 1
    # 客户端返回的译文中含原文公式，应被正确还原（此处模型未使用占位符）
    assert "$x^2$" in outcome.translation


def test_service_restores_placeholder_from_model_output():
    """模型原样保留占位符时，服务端必须还原为公式。"""

    class PlaceholderEchoClient:
        def __init__(self):
            self.sent = ""

        async def translate(self, selected_text, **kwargs):
            self.sent = selected_text
            # 模拟模型：只翻译文字，保留占位符
            return selected_text.replace("The formula", "该公式").replace("stays.", "保持不变。"), {}

    client = PlaceholderEchoClient()
    service = TranslationService(client=client)
    outcome = run(service.translate(TranslationInput(text="The formula $x^2$ stays.")))

    assert "$x^2$" in outcome.translation
    assert "\ue000" not in outcome.translation
    assert "\ue001" not in outcome.translation


def test_service_uses_cache_on_second_call():
    client = RecordingClient("缓存译文")
    service = TranslationService(client=client)
    payload = TranslationInput(text="Repeated sentence for cache.")

    first = run(service.translate(payload))
    second = run(service.translate(payload))

    assert first.cached is False
    assert second.cached is True
    assert len(client.calls) == 1, "命中缓存后不应再调用上游"


def test_service_bypass_cache_calls_upstream_again():
    client = RecordingClient("译文")
    service = TranslationService(client=client)
    payload = TranslationInput(text="Bypass sentence.", bypass_cache=True)

    run(service.translate(payload))
    run(service.translate(payload))
    assert len(client.calls) == 2


def test_service_cache_key_separates_contexts():
    service = TranslationService(client=RecordingClient("x"))
    a = service.normalize(TranslationInput(text="Same sentence.", context_before="ctx A"))
    b = service.normalize(TranslationInput(text="Same sentence.", context_before="ctx B"))
    assert service.build_cache_key(a, a.text) != service.build_cache_key(b, b.text)


def test_service_stream_yields_meta_chunks_done():
    client = RecordingClient("流式译文")
    service = TranslationService(client=client)

    async def collect():
        return [item async for item in service.translate_stream(TranslationInput(text="Stream me."))]

    events = run(collect())
    names = [event["event"] for event in events]
    assert names == ["meta", "chunk", "done"]
    assert events[-1]["data"]["translation"] == "流式译文"
    assert events[0]["data"]["cached"] is False


def test_service_stream_cache_hit_skips_upstream():
    client = RecordingClient("缓存流式译文")
    service = TranslationService(client=client)
    payload = TranslationInput(text="Cache this stream.")

    async def collect():
        return [item async for item in service.translate_stream(payload)]

    run(collect())
    events = run(collect())

    assert events[0]["event"] == "meta"
    assert events[0]["data"]["cached"] is True
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["translation"] == "缓存流式译文"
    assert len(client.calls) == 1, "命中缓存后不应再调用上游"


def test_service_stream_restores_placeholders_across_chunks():
    """占位符被流式分片切开的极端情况：最终译文必须完整还原公式。"""

    class SplittingClient:
        def __init__(self):
            self.sent = ""

        async def translate_stream(self, selected_text, **kwargs):
            self.sent = selected_text
            # 逐字符发送，确保哨兵一定被切开
            for char in selected_text:
                yield char, None

    client = SplittingClient()
    service = TranslationService(client=client)

    async def collect():
        return [item async for item in service.translate_stream(TranslationInput(text="Keep $a+b$ intact."))]

    events = run(collect())
    final = events[-1]["data"]["translation"]
    assert "$a+b$" in final
    assert "\ue000" not in final and "\ue001" not in final

