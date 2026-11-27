"""API 层测试：路由、参数校验、限流、流式 SSE、Key 管理、错误归一化。

翻译请求通过猴子补丁替换掉 DeepSeek 客户端，因此**不访问网络**；
DeepSeek 的真实交互逻辑由 tests/test_deepseek_client.py 覆盖。
"""

from __future__ import annotations

import json

import pytest

from app.errors import AppError, ErrorCode
from app.services.key_store import api_key_store

VALID_KEY = "sk-test-valid-key-1234567890"


@pytest.fixture(autouse=True)
def _reset_rate_limiters():
    """限流器是进程级单例，测试之间必须重置。"""
    from app.api.translate import reset_rate_limiters

    reset_rate_limiters()
    yield
    reset_rate_limiters()


class StubClient:
    """替代 DeepSeekClient 的桩。"""

    translation = "这是译文。"
    chunks = ["这是", "译文", "。"]
    raises: AppError | None = None

    def __init__(self, *args, **kwargs) -> None:  # noqa: D107 - 兼容真实签名
        pass

    async def translate(self, selected_text, **kwargs):
        if self.raises:
            raise self.raises
        return self.translation, {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}

    async def translate_stream(self, selected_text, **kwargs):
        if self.raises:
            raise self.raises
        for chunk in self.chunks:
            yield chunk, None
        yield "", {"total_tokens": 8}

    async def verify_key(self, key=None):
        if self.raises:
            raise self.raises
        return {"valid": True, "model": "deepseek-flash", "checked_via": "models"}


@pytest.fixture
def stub(monkeypatch):
    """把 translate 路由使用的客户端替换为桩。"""
    import app.api.translate as translate_module

    monkeypatch.setattr(translate_module, "DeepSeekClient", StubClient)
    StubClient.raises = None
    StubClient.translation = "这是译文。"
    StubClient.chunks = ["这是", "译文", "。"]
    return StubClient


# ---------------------------------------------------------------------------
# 基础端点
# ---------------------------------------------------------------------------


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_status_reports_no_key_by_default(client):
    payload = client.get("/api/status").json()
    assert payload["api_key_configured"] is False
    assert payload["api_key_source"] == "none"
    assert payload["model"]
    assert payload["limits"]["max_selected_chars"] > 0
    # 状态接口绝不能返回任何形如 Key 的字段
    assert "api_key" not in payload
    assert "deepseek_api_key" not in payload


def test_openapi_schema_is_available(client):
    assert client.get("/openapi.json").status_code == 200


# ---------------------------------------------------------------------------
# API Key 管理
# ---------------------------------------------------------------------------


def test_api_key_put_get_delete_flow(client):
    # 初始：未配置
    assert client.get("/api/settings/api-key").json()["configured"] is False

    # 保存：只返回掩码，不返回明文；默认加密落盘，来源为 saved
    saved = client.put("/api/settings/api-key", json={"api_key": VALID_KEY})
    assert saved.status_code == 200
    payload = saved.json()
    assert payload["configured"] is True
    assert payload["source"] == "saved"
    assert payload["persisted"] is True
    assert payload["masked"].startswith("sk-t")
    assert VALID_KEY not in json.dumps(payload)

    # 查询：同样只有掩码
    status = client.get("/api/settings/api-key").json()
    assert status["configured"] is True
    assert VALID_KEY not in json.dumps(status)

    # 清除
    cleared = client.delete("/api/settings/api-key").json()
    assert cleared["configured"] is False
    assert cleared["persisted"] is False


def _store_file():
    """当前测试使用的密文文件路径（conftest 已重定向到临时目录）。"""
    from app.services.key_store import api_key_store

    return api_key_store.store_file_path()


def test_api_key_persist_false_keeps_memory_only(client):
    """persist=false 时只存内存，重启后需重新填写。"""
    response = client.put(
        "/api/settings/api-key", json={"api_key": VALID_KEY, "persist": False}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["configured"] is True
    assert payload["source"] == "runtime"
    assert payload["persisted"] is False


def test_api_key_survives_process_restart(client):
    """核心诉求：保存后重启后端，无需重新填写 Key。"""
    from app.services.key_store import ApiKeyStore

    first = client.put("/api/settings/api-key", json={"api_key": VALID_KEY}).json()
    assert first["persisted"] is True

    # 模拟进程重启：全新实例读取同一个密文文件
    restarted = ApiKeyStore(_store_file())
    assert restarted.is_configured() is True
    assert restarted.get_effective_key() == VALID_KEY
    assert restarted.source() == "saved"


def test_key_file_contains_no_plaintext(client):
    """磁盘上绝不能出现明文 Key（这是本次需求的直接断言）。"""
    client.put("/api/settings/api-key", json={"api_key": VALID_KEY})

    raw = _store_file().read_text(encoding="utf-8")
    assert VALID_KEY not in raw, "密钥文件中出现了明文 API Key"
    assert VALID_KEY[4:20] not in raw, "密钥文件中出现了 Key 主体片段"
    assert "aes-256-gcm" in raw


def test_persist_toggle_endpoint(client):
    """可在「已保存」与「仅本次运行」之间切换。"""
    client.put("/api/settings/api-key", json={"api_key": VALID_KEY, "persist": False})
    assert client.get("/api/settings/api-key").json()["persisted"] is False

    toggled = client.post("/api/settings/api-key/persist?persist=true")
    assert toggled.status_code == 200
    assert toggled.json()["persisted"] is True

    toggled_back = client.post("/api/settings/api-key/persist?persist=false")
    assert toggled_back.status_code == 200
    assert toggled_back.json()["persisted"] is False


def test_persist_toggle_without_key_returns_clear_error(client):
    response = client.post("/api/settings/api-key/persist?persist=true")
    assert response.status_code == 400
    assert response.json()["code"] == "api_key_missing"


def test_save_degrades_gracefully_when_directory_not_writable(client, monkeypatch):
    """加密落盘失败时不能丢掉 Key，必须降级为「仅本次运行」并说明原因。

    这是真实场景：程序目录只读、磁盘满、权限不足等。
    如果直接报错，用户会完全无法使用；正确做法是本次可用 + 明确告知无法保存。
    """
    from app.services.key_store import api_key_store

    # 让写入必定失败
    monkeypatch.setattr(
        api_key_store,
        "_write_persisted",
        lambda key: False,
        raising=False,
    )
    api_key_store._write_error = "无法写入测试目录：Access denied"

    response = client.put("/api/settings/api-key", json={"api_key": VALID_KEY})
    assert response.status_code == 200, "不应因为无法保存而让整个请求失败"

    payload = response.json()
    assert payload["configured"] is True, "Key 必须仍然可用（降级为内存）"
    assert payload["source"] == "runtime"
    assert payload["persisted"] is False
    assert payload["persist_available"] is False
    assert "Access denied" in payload["persist_error"], "必须把真实原因告诉用户"


def test_persist_available_and_error_are_consistent(client):
    """persist_available 与 persist_error 不能自相矛盾。"""
    payload = client.get("/api/settings/api-key").json()
    if not payload["persist_available"]:
        assert payload["persist_error"], "标记为不可用时必须给出原因"
    if payload["persist_error"]:
        assert payload["persist_available"] is False


def test_api_key_rejects_too_short_value(client):
    response = client.put("/api/settings/api-key", json={"api_key": "short"})
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "api_key_invalid"
    assert "sk-short" not in json.dumps(body)


def test_api_key_verify_without_any_key_returns_clear_error(client):
    response = client.post("/api/settings/api-key/verify", json={})
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "api_key_missing"
    assert "API Key" in body["message"]


def test_api_key_verify_success(client, stub, monkeypatch):
    import app.api.settings_api as settings_module

    monkeypatch.setattr(settings_module, "DeepSeekClient", StubClient)
    response = client.post("/api/settings/api-key/verify", json={"api_key": VALID_KEY})
    assert response.status_code == 200
    payload = response.json()
    assert payload["valid"] is True
    assert VALID_KEY not in json.dumps(payload)


# ---------------------------------------------------------------------------
# 参数校验
# ---------------------------------------------------------------------------


def test_translate_without_api_key_returns_api_key_missing(client):
    response = client.post("/api/translate", json={"text": "Hello world."})
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "api_key_missing"
    assert "设置" in body["message"]


def test_translate_rejects_blank_text(client, stub):
    api_key_store.set_key(VALID_KEY)
    response = client.post("/api/translate", json={"text": "   "})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_translate_rejects_unknown_fields(client, stub):
    api_key_store.set_key(VALID_KEY)
    response = client.post("/api/translate", json={"text": "hello", "nope": 1})
    assert response.status_code == 422
    # 不应把 Pydantic 的原始错误结构直接丢给用户
    assert "Extra inputs" not in json.dumps(response.json(), ensure_ascii=False)


def test_translate_rejects_oversized_text(client, stub):
    api_key_store.set_key(VALID_KEY)
    settings = __import__("app.config", fromlist=["get_settings"]).get_settings()
    huge = "word " * (settings.max_selected_chars // 5 + 100)
    response = client.post("/api/translate", json={"text": huge})
    assert response.status_code == 400
    assert response.json()["code"] == "text_too_long"


def test_translate_rejects_invalid_page_number(client, stub):
    api_key_store.set_key(VALID_KEY)
    response = client.post("/api/translate", json={"text": "hello", "page_number": 0})
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 翻译主流程（使用桩）
# ---------------------------------------------------------------------------


def test_translate_success_returns_translation_and_stats(client, stub):
    api_key_store.set_key(VALID_KEY)
    stub.translation = "损失为 $L = x^2$，如 Fig. 3 所示。"
    response = client.post(
        "/api/translate",
        json={
            "text": "The loss is $L = x^2$ as shown in Fig. 3.",
            "doc_name": "paper.pdf",
            "page_number": 4,
            "source": "pdf",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["translation"] == stub.translation
    assert payload["cached"] is False
    assert payload["char_count"] > 0
    # 公式与图表编号应被保护
    assert payload["protected_count"] >= 2
    assert payload["prompt_version"]


def test_translate_second_identical_request_hits_server_cache(client, stub):
    api_key_store.set_key(VALID_KEY)
    body = {"text": "A sentence to translate.", "source": "manual"}

    first = client.post("/api/translate", json=body).json()
    assert first["cached"] is False

    second = client.post("/api/translate", json=body).json()
    assert second["cached"] is True
    assert second["translation"] == first["translation"]


def test_bypass_cache_forces_new_request(client, stub):
    api_key_store.set_key(VALID_KEY)
    body = {"text": "Another sentence.", "source": "manual"}
    client.post("/api/translate", json=body)
    again = client.post("/api/translate", json={**body, "bypass_cache": True}).json()
    assert again["cached"] is False


def test_upstream_error_is_normalized_to_chinese(client, monkeypatch):
    import app.api.translate as translate_module

    class FailingClient(StubClient):
        def __init__(self, *args, **kwargs):
            pass

        async def translate(self, *args, **kwargs):
            raise AppError(ErrorCode.API_KEY_INVALID, "upstream said bad key")

    monkeypatch.setattr(translate_module, "DeepSeekClient", FailingClient)
    api_key_store.set_key(VALID_KEY)

    response = client.post("/api/translate", json={"text": "hello world"})
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "api_key_invalid"
    assert body["retryable"] is False
    # 不得泄漏内部细节
    assert "upstream said bad key" not in json.dumps(body, ensure_ascii=False)


def test_unexpected_exception_returns_internal_error_without_stacktrace(client, monkeypatch):
    import app.api.translate as translate_module

    class ExplodingClient(StubClient):
        def __init__(self, *args, **kwargs):
            pass

        async def translate(self, *args, **kwargs):
            raise RuntimeError("secret internal detail")

    monkeypatch.setattr(translate_module, "DeepSeekClient", ExplodingClient)
    api_key_store.set_key(VALID_KEY)

    response = client.post("/api/translate", json={"text": "hello world"})
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert "secret internal detail" not in json.dumps(body, ensure_ascii=False)
    assert "Traceback" not in json.dumps(body)


# ---------------------------------------------------------------------------
# 流式
# ---------------------------------------------------------------------------


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        name = "message"
        data = None
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if data is not None:
            events.append((name, data))
    return events


def test_stream_emits_meta_chunks_and_done(client, stub):
    api_key_store.set_key(VALID_KEY)
    response = client.post("/api/translate/stream", json={"text": "Attention works well."})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert "chunk" in names
    assert names[-1] == "done"

    meta = events[0][1]
    assert meta["cached"] is False
    assert meta["model"]

    done = events[-1][1]
    assert done["translation"] == "这是译文。"

    streamed = "".join(data["text"] for name, data in events if name == "chunk")
    assert streamed == "这是译文。"


def test_stream_error_is_reported_as_event(client, monkeypatch):
    import app.api.translate as translate_module

    class FailingClient(StubClient):
        def __init__(self, *args, **kwargs):
            pass

        async def translate_stream(self, *args, **kwargs):
            raise AppError(ErrorCode.API_KEY_MISSING, "no key")
            yield  # pragma: no cover - 使其成为异步生成器

    monkeypatch.setattr(translate_module, "DeepSeekClient", FailingClient)
    api_key_store.set_key(VALID_KEY)

    response = client.post("/api/translate/stream", json={"text": "hello world"})
    events = parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "api_key_missing"


def test_stream_second_call_is_served_from_cache(client, stub):
    api_key_store.set_key(VALID_KEY)
    body = {"text": "Cache me for streaming."}
    client.post("/api/translate/stream", json=body)
    response = client.post("/api/translate/stream", json=body)
    events = parse_sse(response.text)
    assert events[0][1]["cached"] is True


# ---------------------------------------------------------------------------
# 限流
# ---------------------------------------------------------------------------


def test_rate_limit_returns_429_with_retryable_flag(client, stub, monkeypatch):
    import app.api.translate as translate_module
    from app.services.rate_limit import SlidingWindowLimiter

    api_key_store.set_key(VALID_KEY)
    # 把突发限制收紧到 2 次
    monkeypatch.setattr(translate_module, "_burst_limiter", SlidingWindowLimiter(2, 60.0))

    first = client.post("/api/translate", json={"text": "one sentence here"})
    second = client.post("/api/translate", json={"text": "two sentence here"})
    third = client.post("/api/translate", json={"text": "three sentence here"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    body = third.json()
    assert body["code"] == "rate_limited"
    assert body["retryable"] is True
    assert "频繁" in body["message"]


# ---------------------------------------------------------------------------
# 缓存管理
# ---------------------------------------------------------------------------


def test_cache_stats_and_clear(client, stub):
    api_key_store.set_key(VALID_KEY)
    client.post("/api/translate", json={"text": "Cache this sentence."})

    stats = client.get("/api/cache").json()
    assert stats["entries"] >= 1

    cleared = client.delete("/api/cache").json()
    assert cleared["cleared"] >= 1
    assert client.get("/api/cache").json()["entries"] == 0
