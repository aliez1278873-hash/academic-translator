"""Exercise real OPUS-MT inference, the rendered settings, and interrupted API streaming.

Run after building the frontend and preparing the backend environment and bundled model.
The upstream is a loopback HTTP server. The backend starts with an empty, isolated key store.
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from verify_desktop_redesign import CHROME, nav

WORKSPACE = Path(__file__).resolve().parents[1]
PROJECT = WORKSPACE / "academic-translator"
PARTIAL = "不应保留的半句"
TEXT = "Figure 3 shows how light passes through water."


class BrokenConnection(BaseHTTPRequestHandler):
    requests = 0

    def do_POST(self):
        assert self.headers.get("Authorization") == "Bearer sk-isolated-offline-tests-only"
        self.rfile.read(int(self.headers["Content-Length"]))
        type(self).requests += 1
        chunk = {"choices": [{"delta": {"content": PARTIAL}}]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
        self.wfile.flush()
        self.close_connection = True
        self.connection.shutdown(socket.SHUT_WR)

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frontend", type=Path, default=PROJECT / "frontend/dist")
    args = parser.parse_args()
    qa = WORKSPACE / "run-tmp/engine-qa" / uuid.uuid4().hex[:10]
    qa.mkdir(parents=True)
    backend = PROJECT / "backend"
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), BrokenConnection)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    endpoint = f"http://127.0.0.1:{proxy.server_port}"
    env = dict(os.environ, DEEPSEEK_BASE_URL=endpoint, DEEPSEEK_API_KEY="",
               PERSIST_API_KEY="0", KEY_STORE_FILE=str(qa / "isolated-store.json"),
               FRONTEND_DIR=str(args.frontend.resolve()),
               NO_PROXY="127.0.0.1,localhost")
    for key in tuple(env):
        if key.lower() in ("all_proxy", "http_proxy", "https_proxy"):
            del env[key]
    port_file = qa / "port"
    # Disable dotfile loading only in this test process, even on a configured developer machine.
    boot = ("import app.config as cfg; cfg._load_env_files=lambda:None; "
            "import desktop_launcher as launcher; raise SystemExit(launcher.main())")
    with (qa / "backend.log").open("wb") as log:
        venv = backend / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        python = str(venv) if venv.is_file() else sys.executable
        process = subprocess.Popen([python, "-X", "utf8", "-c", boot, "--port-file", str(port_file)],
                                   cwd=backend, env=env, stdout=log, stderr=log,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 30
            while not port_file.exists():
                assert process.poll() is None and time.monotonic() < deadline, "backend failed to start"
                time.sleep(.1)
            url = "http://127.0.0.1:" + port_file.read_text().strip()
            errors = []
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=CHROME, headless=True)
                context = browser.new_context(viewport={"width": 1300, "height": 850})
                page = context.new_page()
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(url, wait_until="networkidle")
                status = context.request.get(url + "/api/status").json()
                assert (status["local_available"] and not status["api_key_configured"]
                        and status["base_url"] == endpoint), "expected local ready, zero keys and loopback API"
                expect(page.get_by_text("本地翻译就绪", exact=True)).to_be_visible()
                nav(page, "文本翻译").click()
                panel = page.get_by_role("region", name="文本翻译")
                editor = panel.locator("textarea")
                editor.fill(TEXT)
                editor.press("Control+Enter")
                result = panel.locator(".whitespace-pre-wrap")
                expect(result).to_contain_text("Figure 3", timeout=90_000)
                translation = result.inner_text()
                assert re.search(r"[\u4e00-\u9fff]", translation) and BrokenConnection.requests == 0
                expect(panel.get_by_text(re.compile("^本地模型 · 翻译完成"))).to_be_visible()
                page.screenshot(path=qa / "local.png")

                page.get_by_role("button", name="设置", exact=True).click()
                dialog = page.get_by_role("dialog")
                expect(dialog.get_by_role("radio", name=re.compile("免费本地模型"))).to_be_checked()
                dialog.get_by_role("radio", name=re.compile("DeepSeek API")).check()
                dialog.locator('input[type="password"]').fill("sk-isolated-offline-tests-only")
                dialog.get_by_role("button", name="保存密钥").click()
                expect(dialog.get_by_text("已配置", exact=True)).to_be_visible()
                page.screenshot(path=qa / "settings-api.png")
                dialog.get_by_role("button", name="完成", exact=True).click()
                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="设置", exact=True).click()
                expect(dialog.get_by_role("radio", name=re.compile("DeepSeek API"))).to_be_checked()
                dialog.get_by_role("button", name="完成", exact=True).click()
                nav(page, "文本翻译").click()
                editor.fill(TEXT)
                editor.press("Control+Enter")
                expect(panel.get_by_text(re.compile("^网络异常，已用本地模型"))).to_be_visible(timeout=90_000)
                assert result.inner_text() == translation and PARTIAL not in result.inner_text()
                assert BrokenConnection.requests == 1 and not errors
                page.screenshot(path=qa / "fallback.png")
                print(json.dumps({"local_without_key": translation, "fallback_result": result.inner_text(),
                                  "api_calls": BrokenConnection.requests, "preference_restored": True,
                                  "draft_replaced": True, "page_errors": errors}, ensure_ascii=False))
                browser.close()
        finally:
            process.terminate()
            process.wait(timeout=10)
            proxy.shutdown()
            proxy.server_close()


if __name__ == "__main__":
    main()
