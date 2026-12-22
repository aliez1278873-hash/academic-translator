"""Exercise production routing with deterministic model boundaries and no external requests."""

import asyncio
import json
import threading

import pytest

from app.errors import AppError, ErrorCode
from app.services import local_engine


def test_cancellation_waits_for_current_native_batch(monkeypatch):
    async def scenario():
        started = asyncio.Event()
        stopped = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def translate(_text, cancelled):
            loop.call_soon_threadsafe(started.set)
            assert cancelled.wait(timeout=2)
            loop.call_soon_threadsafe(stopped.set)
            assert release.wait(timeout=2)
            return "译文"

        monkeypatch.setattr(local_engine, "_translate", translate)
        task = asyncio.create_task(local_engine.translate_local("A local passage."))
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            task.cancel()
            await asyncio.wait_for(stopped.wait(), timeout=2)
            assert not task.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


@pytest.fixture
def model_pair(monkeypatch):
    from app.api import translate as routes

    class Cloud:
        error = None
        calls = 0

        def __init__(self, *args, **kwargs):
            pass

        async def translate(self, text, **kwargs):
            Cloud.calls += 1
            if self.error:
                raise AppError(self.error)
            return "云端 " + text, {}

        async def translate_stream(self, text, **kwargs):
            Cloud.calls += 1
            yield "云端 ", {}
            if self.error:
                raise AppError(self.error)
            yield text, {}

    local_calls = []

    async def offline(text):
        local_calls.append(text)
        return "本地 " + text

    monkeypatch.setattr(routes, "DeepSeekClient", Cloud)
    monkeypatch.setattr(local_engine, "translate_local", offline)
    monkeypatch.setattr(local_engine, "local_model_available", lambda: True)
    routes.reset_rate_limiters()
    return Cloud, local_calls


def test_local_never_calls_api_or_requires_key(client, model_pair):
    cloud, local_calls = model_pair
    data = client.post("/api/translate", json={"text": "Use $x$.", "engine": "local"}).json()
    assert data["engine"] == "local" and data["fallback_reason"] == ""
    assert data["translation"] == "本地 Use $x$."
    assert data["model"] == local_engine.LOCAL_MODEL
    assert len(local_calls) == 1 and cloud.calls == 0


@pytest.mark.parametrize("engine", ["api", "local"])
def test_layout_inline_objects(client, model_pair, engine):
    payload = {"text": "Use [[F1]] to estimate [[F0]].", "engine": engine}
    response = client.post("/api/translate/layout-block", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["parts"] == [("云端" if engine == "api" else "本地") + " Use ", 1, " to estimate ", 0, "."]
    assert response.json()["engine"] == engine


@pytest.mark.parametrize("bad", ["", "[[KEEP:1]][[KEEP:1]]", "[[KEEP:1]][[F8]]"])
def test_layout_rejects_damaged_objects_before_cache(client, model_pair, monkeypatch, bad):
    cloud, _ = model_pair
    async def corrupt(self, text, **kwargs):
        return "错误的译句" + bad, {}
    payload = {"text": "This object is [[F0]]."}
    with monkeypatch.context() as patch:
        patch.setattr(cloud, "translate", corrupt)
        assert client.post("/api/translate/layout-block", json=payload).status_code != 200
    assert client.post("/api/translate/layout-block", json=payload).json()["cached"] is False


@pytest.mark.parametrize("code", [ErrorCode.NETWORK_ERROR, ErrorCode.UPSTREAM_TIMEOUT])
def test_fallback_cache_never_masks_recovered_cloud(client, model_pair, code):
    cloud, local_calls = model_pair
    cloud.error = code
    payload = {"text": "Use $x$.", "engine": "api"}
    first = client.post("/api/translate", json=payload).json()
    assert first["fallback_reason"] == code.value and first["engine"] == "local"
    assert first["translation"] == "本地 Use $x$."
    assert client.post("/api/translate", json=payload).json()["cached"]
    cloud.error = None
    recovered = client.post("/api/translate", json=payload).json()
    assert recovered["engine"] == "api" and not recovered["cached"]
    assert recovered["translation"] == "云端 Use $x$."
    assert len(local_calls) == 1 and cloud.calls == 3


def test_stream_resets_partial_cloud_output_and_replaces_identity(client, model_pair):
    cloud, _ = model_pair
    cloud.error = ErrorCode.NETWORK_ERROR
    response = client.post("/api/translate/stream", json={"engine": "api", "text": "Keep Figure 8."})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[0]["engine"] == "api" and events[1]["text"] == "云端 "
    assert events[2]["engine"] == "local" and events[2]["fallback_reason"] == "network_error"
    assert events[-1]["translation"] == "本地 Keep Figure 8."


@pytest.mark.parametrize("code", [ErrorCode.API_KEY_INVALID, ErrorCode.API_KEY_MISSING, ErrorCode.INSUFFICIENT_BALANCE, ErrorCode.CANCELLED])
def test_non_network_errors_do_not_silently_change_engine(client, model_pair, code):
    cloud, local_calls = model_pair
    cloud.error = code
    response = client.post("/api/translate", json={"text": "Test."})
    assert response.json()["code"] == code.value and not local_calls


def test_status_identifies_both_engines_and_local_readiness(client, model_pair):
    status = client.get("/api/status").json()
    assert status["local_available"] and status["local_model"] == local_engine.LOCAL_MODEL
    assert status["local_profile"] != status["translation_profile"]
