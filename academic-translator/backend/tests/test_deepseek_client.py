"""DeepSeek 客户端测试。

使用 httpx.MockTransport 注入假的上游，**完全不访问网络**，因此可以在
离线环境中验证：
- 请求体构造是否正确（模型、流式开关、思考模式、prompt 内容）
- 流式 SSE 解析、用量统计
- 各类错误的映射（401/429/5xx/超时/网络异常/空响应）
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.services.deepseek_client import DeepSeekClient
from app.services.key_store import api_key_store

VALID_KEY = "sk-test-valid-key-1234567890"


def run(coro):
    """在同步测试中运行协程，避免依赖 pytest-asyncio。"""
    return asyncio.run(coro)


def make_client(handler) -> DeepSeekClient:
    """构造注入了假 transport 的客户端。"""
    api_key_store.set_key(VALID_KEY)
    return DeepSeekClient(get_settings(), transport=httpx.MockTransport(handler))


def sse_stream(chunks: list[dict], *, usage: dict | None = None) -> bytes:
    """构造 OpenAI 风格的 SSE 响应体。"""
    lines: list[str] = []
    for chunk in chunks:
        lines.append(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n")
    if usage is not None:
        final = {
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": usage,
        }
        lines.append(f"data: {json.dumps(final)}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def delta_chunk(text: str) -> dict:
    return {"choices": [{"index": 0, "delta": {"content": text}}]}


# ---------------------------------------------------------------------------
# 非流式
# ---------------------------------------------------------------------------


def test_translate_sends_expected_payload_and_returns_text():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": "  译文内容  "}}
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "total_tokens": 150,
                    "prompt_tokens_details": {"cached_tokens": 64},
                },
            },
        )

    client = make_client(handler)
    text, usage = run(client.translate("Hello world", doc_name="p.pdf", page_number=2))

    assert text == "译文内容"
    assert usage["total_tokens"] == 150
    assert usage["cached_tokens"] == 64

    assert captured["url"].endswith("/chat/completions")
    assert captured["auth"] == f"Bearer {VALID_KEY}"

    body = captured["body"]
    assert body["model"] == get_settings().deepseek_model
    assert body["stream"] is False
    # 默认关闭思考模式（翻译场景优先首字延迟）
    assert body["thinking"] == {"type": "disabled"}
    assert "temperature" in body
    assert body["max_tokens"] > 0

    # 系统 Prompt 必须是学术专用 Prompt，而不是通用「翻译成中文」
    system_prompt = body["messages"][0]["content"]
    assert body["messages"][0]["role"] == "system"
    assert "学术" in system_prompt
    assert "LaTeX" in system_prompt
    # 用户消息包含文献定位
    assert "p.pdf" in body["messages"][1]["content"]


def test_translate_omits_context_when_absent():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}], "usage": {}}
        )

    client = make_client(handler)
    run(client.translate("Only the selection."))
    user_prompt = captured["body"]["messages"][1]["content"]
    assert "前文上下文" not in user_prompt
    assert "后文上下文" not in user_prompt


def test_translate_includes_context_when_provided():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}], "usage": {}}
        )

    client = make_client(handler)
    run(
        client.translate(
            "target sentence", context_before="previous text", context_after="following text"
        )
    )
    user_prompt = captured["body"]["messages"][1]["content"]
    assert "previous text" in user_prompt
    assert "following text" in user_prompt
    assert "不要翻译" in user_prompt


def test_missing_api_key_raises_api_key_missing():
    api_key_store.clear_key()
    client = DeepSeekClient(get_settings(), transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is ErrorCode.API_KEY_MISSING


# ---------------------------------------------------------------------------
# 流式
# ---------------------------------------------------------------------------


def test_translate_stream_collects_deltas_and_usage():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is True
        assert body["stream_options"] == {"include_usage": True}
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_stream(
                [delta_chunk("注意"), delta_chunk("力机制"), delta_chunk("有效。")],
                usage={"prompt_tokens": 10, "completion_tokens": 6, "total_tokens": 16},
            ),
        )

    client = make_client(handler)

    async def collect():
        pieces = []
        usage = {}
        async for delta, chunk_usage in client.translate_stream("Attention works."):
            if chunk_usage:
                usage = chunk_usage
            if delta:
                pieces.append(delta)
        return "".join(pieces), usage

    text, usage = run(collect())
    assert text == "注意力机制有效。"
    assert usage["total_tokens"] == 16


def test_translate_stream_ignores_reasoning_content():
    """思考模式的 reasoning_content 不应混入译文。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_stream(
                [
                    {"choices": [{"delta": {"reasoning_content": "让我想想…"}}]},
                    delta_chunk("正式译文"),
                ]
            ),
        )

    client = make_client(handler)

    async def collect():
        pieces = []
        async for delta, _ in client.translate_stream("text"):
            if delta:
                pieces.append(delta)
        return "".join(pieces)

    assert run(collect()) == "正式译文"


def test_translate_stream_raises_on_empty_output():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b"data: [DONE]\n\n",
        )

    client = make_client(handler)

    async def collect():
        async for _ in client.translate_stream("text"):
            pass

    with pytest.raises(AppError) as excinfo:
        run(collect())
    assert excinfo.value.code is ErrorCode.BAD_RESPONSE


# ---------------------------------------------------------------------------
# 错误映射
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, ErrorCode.INVALID_REQUEST),
        (401, ErrorCode.API_KEY_INVALID),
        (402, ErrorCode.INSUFFICIENT_BALANCE),
        (422, ErrorCode.INVALID_REQUEST),
        (429, ErrorCode.RATE_LIMITED),
        (500, ErrorCode.UPSTREAM_ERROR),
        (503, ErrorCode.UPSTREAM_OVERLOADED),
    ],
)
def test_upstream_status_is_mapped_to_user_friendly_error(status, expected):
    client = make_client(lambda request: httpx.Response(status, json={"error": "boom"}))
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is expected
    # 对外提示必须是中文，且不包含原始 JSON
    assert "boom" not in excinfo.value.user_message


def test_timeout_is_mapped_to_upstream_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    client = make_client(handler)
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is ErrorCode.UPSTREAM_TIMEOUT


def test_network_error_is_mapped_to_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(handler)
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is ErrorCode.NETWORK_ERROR


def test_malformed_json_body_is_bad_response():
    client = make_client(
        lambda request: httpx.Response(200, content=b"<html>not json</html>")
    )
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is ErrorCode.BAD_RESPONSE


def test_empty_choices_is_bad_response():
    client = make_client(lambda request: httpx.Response(200, json={"choices": []}))
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is ErrorCode.BAD_RESPONSE


def test_length_finish_reason_maps_to_token_limit():
    client = make_client(
        lambda request: httpx.Response(
            200,
            json={"choices": [{"finish_reason": "length", "message": {"content": ""}}]},
        )
    )
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert excinfo.value.code is ErrorCode.TOKEN_LIMIT


# ---------------------------------------------------------------------------
# Key 校验
# ---------------------------------------------------------------------------


def test_verify_key_uses_models_endpoint():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}]})

    client = make_client(handler)
    result = run(client.verify_key())
    assert result["valid"] is True
    assert captured["path"] == "/models"


def test_verify_key_reports_invalid_key():
    client = make_client(lambda request: httpx.Response(401, json={"error": "bad key"}))
    with pytest.raises(AppError) as excinfo:
        run(client.verify_key())
    assert excinfo.value.code is ErrorCode.API_KEY_INVALID


def test_verify_key_falls_back_to_chat_when_models_unavailable():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/models":
            return httpx.Response(404)
        return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}]})

    client = make_client(handler)
    result = run(client.verify_key())
    assert result["checked_via"] == "chat"
    assert calls == ["/models", "/chat/completions"]


def test_api_key_never_appears_in_error_detail():
    """错误详情用于日志，必须不包含 Key 明文。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": f"invalid key {VALID_KEY}"})

    client = make_client(handler)
    with pytest.raises(AppError) as excinfo:
        run(client.translate("hello"))
    assert VALID_KEY not in excinfo.value.detail
