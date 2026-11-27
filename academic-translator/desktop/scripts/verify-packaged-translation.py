"""离线检查打包后的翻译后端；仅连接本机桩服务，不使用真实密钥。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[3]
DESKTOP = Path(__file__).resolve().parents[1]
FAKE_KEY = "sk-offline-desktop-verification-only"
SOURCE = "Fig. 4. Curves from Eq. (2) show $x_i$ and [7]."
state: dict = {"mode": "drop", "requests": 0, "marker_count": 0}


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        assert self.path == "/chat/completions"
        assert self.headers.get("Authorization") == f"Bearer {FAKE_KEY}"
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state["requests"] += 1
        if state["mode"] == "disconnect":
            self.close_connection = True
            return
        prompt = data["messages"][-1]["content"]
        # 独立读取真实请求中的保护标记，不依赖源码导入或真正的模型服务。
        markers = list(dict.fromkeys(re.findall(r"\[\[KEEP:\d+\]\]", prompt)))
        state["marker_count"] = len(markers)
        content = "曲线一致。" if state["mode"] == "drop" else "示意图：" + " ".join(markers)
        if data.get("stream"):
            frames = [
                {"choices": [{"delta": {"content": content}}]},
                {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
            ]
            body = "".join("data: " + json.dumps(frame, ensure_ascii=False) + "\n\n" for frame in frames)
            body += "data: [DONE]\n\n"
            mime = "text/event-stream"
        else:
            body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
            mime = "application/json"
        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", type=Path, default=DESKTOP / "build/installer/win-unpacked/resources/backend/academic-translator-server.exe")
    args = parser.parse_args()
    backend = args.backend.resolve()
    assert backend.is_file(), backend
    qa_parent = ROOT / "run-tmp/packaged-translation-1.2.0"
    qa_parent.mkdir(parents=True, exist_ok=True)
    qa = Path(tempfile.mkdtemp(prefix="run-", dir=qa_parent))
    port_file = qa / "backend-port.txt"
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    env = os.environ.copy()
    env.update({
        "DEEPSEEK_API_KEY": FAKE_KEY,
        "DEEPSEEK_BASE_URL": f"http://127.0.0.1:{upstream.server_port}",
        "KEY_STORE_FILE": str(qa / "isolated-key-store.json"),
        "PERSIST_API_KEY": "0",
        "RATE_LIMIT_PER_MINUTE": "100",
        "RATE_LIMIT_BURST": "100",
        "PYTHONUTF8": "1",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    })
    for proxy_name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(proxy_name, None)
    opener = build_opener(ProxyHandler({}))
    process = None
    with (qa / "backend.log").open("wb") as log:
        try:
            process = subprocess.Popen(
                [str(backend), "--port", "0", "--port-file", str(port_file), "--log-level", "warning"],
                cwd=backend.parent, env=env, stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + 60
            while not port_file.is_file():
                assert process.poll() is None, "packaged backend exited during startup"
                assert time.monotonic() < deadline, "packaged backend startup timed out"
                time.sleep(0.1)
            base = "http://127.0.0.1:" + port_file.read_text().strip()

            def request(path, data=None):
                body = None if data is None else json.dumps(data).encode()
                req = Request(base + path, data=body, headers={"Content-Type": "application/json"})
                try:
                    with opener.open(req, timeout=90) as result:
                        return result.status, result.read().decode()
                except HTTPError as error:
                    return error.code, error.read().decode()

            status_code, status_body = request("/api/status")
            status = json.loads(status_body)
            assert status_code == 200 and status["prompt_version"] == "academic-v2", status.get("prompt_version")
            assert json.loads(request("/api/meta/prompt")[1])["prompt_version"] == "academic-v2"
            assert status["base_url"] == f"http://127.0.0.1:{upstream.server_port}", "backend must use loopback mock"
            payload = {"text": SOURCE, "doc_name": "offline-regression", "source": "manual"}

            code, body = request("/api/translate", payload)
            assert code >= 400, "lost protected marker was accepted as a successful translation"
            assert state["marker_count"] >= 3, f"test did not exercise protected markers (mock requests: {state['requests']})"
            fault_code = json.loads(body)["code"]
            assert json.loads(request("/api/cache")[1])["entries"] == 0, "invalid response entered cache"
            for _ in range(2):
                before = state["requests"]
                code, body = request("/api/translate/stream", payload)
                assert code == 200 and "event: error" in body and "event: done" not in body
                assert state["requests"] == before + 1, "invalid result was served from cache"
                assert json.loads(request("/api/cache")[1])["entries"] == 0

            state["mode"] = "preserve"
            code, body = request("/api/translate/stream", payload)
            assert code == 200 and "event: done" in body and "event: error" not in body
            events = [json.loads(block.split("data: ", 1)[1]) for block in body.strip().split("\n\n") if block.startswith("event: done")]
            translation = events[0]["translation"]
            for fragment in ("Fig. 4", "Eq. (2)", "$x_i$", "[7]"):
                assert fragment in translation, f"protected content missing: {fragment}"
            assert "[[KEEP:" not in translation and "\ue000" not in translation and "\ue001" not in translation
            before = state["requests"]
            code, body = request("/api/translate", payload)
            assert code == 200 and json.loads(body)["cached"] is True
            assert state["requests"] == before
            assert status["local_available"] and status["local_model"]
            sample = {"text": "Figure 3 shows how light passes through water.", "source": "manual", "bypass_cache": True}
            code, body = request("/api/translate", {**sample, "engine": "local"})
            local = json.loads(body)
            assert code == 200 and local["engine"] == "local", local
            assert local["model"] == status["local_model"] and not local["fallback_reason"]
            assert "Figure 3" in local["translation"] and re.search(r"[\u4e00-\u9fff]", local["translation"])
            assert state["requests"] == before, "explicit local translation contacted the API"
            state["mode"] = "disconnect"
            for path in ("/api/translate", "/api/translate/stream"):
                code, body = request(path, {**sample, "engine": "api"})
                assert code == 200, body
                if path.endswith("/stream"):
                    assert "event: error" not in body
                    done = [block for block in body.split("\n\n") if block.startswith("event: done")]
                    assert len(done) == 1, body
                    metadata = [block for block in body.split("\n\n") if block.startswith("event: meta")]
                    assert len(metadata) == 2, body
                    result = {**json.loads(metadata[-1].split("data: ", 1)[1]),
                              **json.loads(done[0].split("data: ", 1)[1])}
                else:
                    result = json.loads(body)
                assert result["engine"] == "local" and result["fallback_reason"] == "network_error", result
                assert result["translation"] == local["translation"]
            print(json.dumps({
                "prompt_version": status["prompt_version"],
                "lost_marker_error": fault_code,
                "nonstream_rejects_loss": True,
                "stream_rejects_loss_without_done": True,
                "invalid_output_not_cached": True,
                "valid_output_restores_protected_content": True,
                "valid_output_cache_hit": True,
                "bundled_offline_translation": local["translation"],
                "network_fallback_in_both_endpoints": True,
                "mock_requests": state["requests"],
            }, ensure_ascii=False))
        finally:
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            upstream.shutdown()
            upstream.server_close()


if __name__ == "__main__":
    main()
