"""DeepSeek 官方 API 客户端。

- 使用官方 base_url `https://api.deepseek.com`（OpenAI 兼容的 /chat/completions）。
- 支持流式（SSE）与非流式两种模式；流式可显著降低首字延迟。
- 所有上游异常统一映射为 `AppError`，绝不把底层堆栈暴露给前端。
- **API Key 只在此处从服务端 Key 仓库取出，附加到请求头，不进入任何日志。**

为便于测试，构造函数接受可选的 `transport`（httpx 的 transport 实现），
生产代码不需要传。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.errors import AppError, ErrorCode, map_upstream_status
from app.logging_config import redact, safe_exc_text
from app.services.key_store import api_key_store
from app.services.prompts import build_messages

# 无需请求体即可验证 Key 有效性的轻量接口
_MODELS_PATH = "/models"
_CHAT_PATH = "/chat/completions"


class DeepSeekClient:
    """DeepSeek Chat Completions 客户端。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._transport = transport
        self._timeout = timeout

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------

    def _resolve_key(self) -> str:
        key = api_key_store.get_effective_key()
        if not key:
            raise AppError(
                ErrorCode.API_KEY_MISSING,
                "no api key configured (neither runtime nor env)",
            )
        return key

    def _timeout_config(self) -> httpx.Timeout:
        total = self._timeout or self._settings.request_timeout
        return httpx.Timeout(
            total,
            connect=min(self._settings.connect_timeout, total),
            # 流式场景下两次数据之间允许的间隔：给足时间，避免长文本被误判超时
            read=total,
            write=total,
            pool=min(30.0, total),
        )

    def _build_client(self) -> httpx.AsyncClient:
        try:
            return httpx.AsyncClient(
                base_url=self._settings.deepseek_base_url,
                timeout=self._timeout_config(),
                transport=self._transport,
                headers={"Accept": "application/json", "User-Agent": "academic-translator/1.0"},
            )
        except (ValueError, ImportError) as exc:
            # httpx parses environment proxy URLs while constructing the client.
            raise AppError(ErrorCode.NETWORK_ERROR, "invalid client or proxy configuration") from exc

    def _usage_payload(self, usage: dict[str, Any] | None) -> dict[str, int]:
        """把上游 usage 归一化，避免把整个对象透传给前端。"""
        if not isinstance(usage, dict):
            return {}
        out: dict[str, int] = {}
        for src, dst in (
            ("prompt_tokens", "prompt_tokens"),
            ("completion_tokens", "completion_tokens"),
            ("total_tokens", "total_tokens"),
        ):
            value = usage.get(src)
            if isinstance(value, int):
                out[dst] = value
        details = usage.get("prompt_tokens_details")
        if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
            out["cached_tokens"] = details["cached_tokens"]
        return out

    @staticmethod
    def _extract_delta(payload: dict[str, Any]) -> str:
        """从流式分片中取出增量文本。思考模式的内容不计入译文。"""
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        first = choices[0]
        if not isinstance(first, dict):
            return ""
        delta = first.get("delta")
        if isinstance(delta, dict):
            content = delta.get("content")
            if isinstance(content, str):
                return content
        # 少数兼容实现会直接给 message.content
        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
        return ""

    def _build_payload(
        self,
        selected_text: str,
        *,
        context_before: str,
        context_after: str,
        doc_name: str,
        page_number: int | None,
        extra_instruction: str,
        stream: bool,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        messages = build_messages(
            selected_text,
            context_before=context_before,
            context_after=context_after,
            doc_name=doc_name,
            page_number=page_number,
            extra_instruction=extra_instruction,
        )

        payload: dict[str, Any] = {
            "model": self._settings.deepseek_model,
            "messages": messages,
            "stream": stream,
            "max_tokens": max_tokens or self._settings.max_output_tokens,
            "thinking": {
                "type": "enabled" if self._settings.deepseek_thinking else "disabled"
            },
        }
        # 思考模式下 temperature 不生效，因此仅在关闭思考模式时下发，
        # 避免发送无意义的参数。
        if not self._settings.deepseek_thinking:
            payload["temperature"] = self._settings.deepseek_temperature
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    def _translate_httpx_error(self, exc: Exception) -> AppError:
        if isinstance(exc, httpx.TimeoutException):
            return AppError(ErrorCode.UPSTREAM_TIMEOUT, safe_exc_text(exc))
        if isinstance(exc, httpx.HTTPError):
            return AppError(ErrorCode.NETWORK_ERROR, safe_exc_text(exc))
        return AppError(ErrorCode.INTERNAL_ERROR, safe_exc_text(exc))

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------

    async def verify_key(self, key: str | None = None) -> dict[str, Any]:
        """验证 API Key 是否可用。

        优先请求轻量的 /models 接口；部分网关可能不支持，则回退到一次
        极小的 chat 请求来判定。
        """
        candidate = (key or "").strip() or api_key_store.get_effective_key()
        if not candidate:
            raise AppError(ErrorCode.API_KEY_MISSING, "verify called without key")

        headers = {"Authorization": f"Bearer {candidate}"}
        async with self._build_client() as client:
            try:
                response = await client.get(_MODELS_PATH, headers=headers)
            except Exception as exc:  # noqa: BLE001 - 统一转换为 AppError
                raise self._translate_httpx_error(exc) from exc

            if response.status_code == 200:
                return {
                    "valid": True,
                    "model": self._settings.deepseek_model,
                    "checked_via": "models",
                }
            if response.status_code not in (404, 405):
                raise map_upstream_status(
                    response.status_code, self._safe_body_excerpt(response)
                )

            # /models 不可用，回退到最小 chat 请求
            try:
                probe = await client.post(
                    _CHAT_PATH,
                    headers=headers,
                    json={
                        "model": self._settings.deepseek_model,
                        "messages": [{"role": "user", "content": "ping"}],
                        "max_tokens": 1,
                        "stream": False,
                        "thinking": {"type": "disabled"},
                    },
                )
            except Exception as exc:  # noqa: BLE001
                raise self._translate_httpx_error(exc) from exc

            if probe.status_code == 200:
                return {
                    "valid": True,
                    "model": self._settings.deepseek_model,
                    "checked_via": "chat",
                }
            raise map_upstream_status(
                probe.status_code, self._safe_body_excerpt(probe)
            )

    @staticmethod
    def _safe_body_excerpt(response: httpx.Response, limit: int = 300) -> str:
        """提取用于日志的上游错误摘要。

        上游的错误响应偶尔会回显请求头中的凭据（例如
        `{"error":"invalid key sk-..."}`）。这里在**进入错误对象之前**就做脱敏，
        而不是只依赖日志层的兜底过滤器，避免 Key 通过错误详情泄漏到任何地方。
        """
        try:
            text = response.text
        except Exception:  # noqa: BLE001
            return ""
        return redact(text[:limit])

    async def translate(
        self,
        selected_text: str,
        *,
        context_before: str = "",
        context_after: str = "",
        doc_name: str = "",
        page_number: int | None = None,
        extra_instruction: str = "",
        max_tokens: int | None = None,
    ) -> tuple[str, dict[str, int]]:
        """非流式翻译，返回 (译文, usage)。"""
        key = self._resolve_key()
        payload = self._build_payload(
            selected_text,
            context_before=context_before,
            context_after=context_after,
            doc_name=doc_name,
            page_number=page_number,
            extra_instruction=extra_instruction,
            stream=False,
            max_tokens=max_tokens,
        )

        async with self._build_client() as client:
            try:
                response = await client.post(
                    _CHAT_PATH,
                    headers={"Authorization": f"Bearer {key}"},
                    json=payload,
                )
            except Exception as exc:  # noqa: BLE001
                raise self._translate_httpx_error(exc) from exc

        if response.status_code != 200:
            raise map_upstream_status(
                response.status_code, self._safe_body_excerpt(response)
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise AppError(ErrorCode.BAD_RESPONSE, safe_exc_text(exc)) from exc

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AppError(ErrorCode.BAD_RESPONSE, "no choices in response")

        message = choices[0].get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            finish = choices[0].get("finish_reason")
            if finish == "length":
                raise AppError(ErrorCode.TOKEN_LIMIT, "finish_reason=length")
            raise AppError(ErrorCode.BAD_RESPONSE, "empty content from upstream")

        return content.strip(), self._usage_payload(data.get("usage"))

    async def translate_stream(
        self,
        selected_text: str,
        *,
        context_before: str = "",
        context_after: str = "",
        doc_name: str = "",
        page_number: int | None = None,
        extra_instruction: str = "",
        max_tokens: int | None = None,
    ) -> AsyncIterator[tuple[str, dict[str, int] | None]]:
        """流式翻译。

        逐条产出 `(增量文本, usage|None)`；最后一条的 usage 为整次请求的统计。
        上游错误在迭代过程中以 AppError 抛出。
        """
        key = self._resolve_key()
        payload = self._build_payload(
            selected_text,
            context_before=context_before,
            context_after=context_after,
            doc_name=doc_name,
            page_number=page_number,
            extra_instruction=extra_instruction,
            stream=True,
            max_tokens=max_tokens,
        )

        async with self._build_client() as client:
            try:
                async with client.stream(
                    "POST",
                    _CHAT_PATH,
                    headers={"Authorization": f"Bearer {key}"},
                    json=payload,
                ) as response:
                    if response.status_code != 200:
                        body = (await response.aread()).decode(
                            "utf-8", errors="replace"
                        )[:300]
                        raise map_upstream_status(response.status_code, body)

                    produced_any = False
                    completed = False
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        if not line.startswith("data:"):
                            continue
                        raw = line[len("data:") :].strip()
                        if not raw or raw == "[DONE]":
                            if raw == "[DONE]":
                                completed = True
                                break
                            continue
                        try:
                            chunk = json.loads(raw)
                        except ValueError:
                            # 单条分片解析失败不应中断整个流
                            continue

                        if any(choice.get("finish_reason") for choice in chunk.get("choices", [])):
                            completed = True
                        delta = self._extract_delta(chunk)
                        usage = self._usage_payload(chunk.get("usage"))
                        if delta:
                            produced_any = True
                            yield delta, usage or None
                        elif usage:
                            yield "", usage

            except AppError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise self._translate_httpx_error(exc) from exc

        if not completed:
            raise AppError(ErrorCode.NETWORK_ERROR, "upstream stream closed before completion")
        if not produced_any:
            raise AppError(ErrorCode.BAD_RESPONSE, "stream produced no content")


def iter_sse_events(event: str, data: dict[str, Any]) -> Iterator[str]:
    """把结构化事件编码为 SSE 报文（供 API 层复用）。"""
    yield f"event: {event}\n"
    yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
