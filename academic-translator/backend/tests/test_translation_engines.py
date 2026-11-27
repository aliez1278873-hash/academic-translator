"""Exercise production routing with deterministic model boundaries and no external requests."""

import json

import pytest

from app.errors import AppError, ErrorCode
from app.services import local_engine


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
