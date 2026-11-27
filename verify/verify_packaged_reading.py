"""Start the packaged Electron reader twice using an isolated profile and a local-only endpoint."""

import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "academic-translator/desktop/build/installer/win-unpacked/学术文献翻译工具.exe"
PDF = ROOT / "verify/sample.pdf"


@contextmanager
def open_reader(pw, profile, *files):
    port_file = profile / "DevToolsActivePort"
    port_file.unlink(missing_ok=True)
    env = {**os.environ, "DEEPSEEK_API_KEY": "", "DEEPSEEK_BASE_URL": "http://127.0.0.1:1",
           "KEY_STORE_FILE": str(profile / "qa-key-store.json"), "PERSIST_API_KEY": "0"}
    proc = subprocess.Popen([str(EXE), f"--user-data-dir={profile}", "--remote-debugging-port=0", *map(str, files)],
                            env=env, cwd=EXE.parent)
    page = None
    try:
        deadline = time.monotonic() + 75
        while not port_file.is_file() or not port_file.read_text().strip():
            assert proc.poll() is None and time.monotonic() < deadline, "Electron startup failed"
            time.sleep(.1)
        port = int(port_file.read_text().splitlines()[0])
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        context = browser.contexts[0]
        session = browser.new_browser_cdp_session()
        while time.monotonic() < deadline and page is None:
            session.send("Target.getTargets")
            page = next((tab for tab in context.pages if tab.url.startswith("app://translator/")), None)
            if page is None:
                time.sleep(.1)
        assert page is not None
        yield page
    finally:
        if page and not page.is_closed():
            page.evaluate("setTimeout(() => window.close(), 0)")
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            proc.wait(timeout=10)
            raise


def main():
    output = ROOT / "run-tmp/desktop-qa-131"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temp, sync_playwright() as pw:
        profile = Path(temp)
        with open_reader(pw, profile, PDF) as page:
            expect(page.locator(".textLayer span").first).to_be_visible(timeout=60000)
            status = page.evaluate("async () => (await fetch('/api/status')).json()")
            assert status["version"] == "1.3.1" and status["local_available"] and not status["api_key_configured"], status
            assert page.evaluate("Boolean(window.academicDesktop)")
            expect(page.get_by_role("button", name="打开 sample.pdf", exact=True)).to_be_enabled()
            line = next(span for span in page.locator(".textLayer span").all() if len(span.inner_text().strip()) >= 18)
            bounds = line.bounding_box()
            y = bounds["y"] + bounds["height"] / 2
            page.mouse.move(bounds["x"] + 2, y)
            page.mouse.down()
            page.mouse.move(bounds["x"] + bounds["width"] - 2, y, steps=18)
            page.mouse.up()
            page.get_by_role("button", name="薄荷绿标记").click()
            expect(page.locator(".reading-mark-stroke").first).to_be_visible()
            page.mouse.move(bounds["x"] + 2, y)
            page.mouse.down()
            page.mouse.move(bounds["x"] + bounds["width"] - 2, y, steps=18)
            page.mouse.up()
            page.get_by_role("button", name="笔记", exact=True).click()
            page.get_by_label("笔记内容").fill("复读此段时比较实验条件。")
            page.get_by_label("笔记字体").select_option("serif")
            page.get_by_label("笔记字号").select_option("18")
            page.get_by_role("button", name="保存笔记").click()
            expect(page.locator(".note-pin")).to_be_visible()
            expect(page.locator(".note-passage").first).to_be_visible()
            page.screenshot(path=str(output / "reader.png"))
        with open_reader(pw, profile) as page:
            page.get_by_role("button", name="打开 sample.pdf", exact=True).click()
            expect(page.locator(".reading-mark-stroke").first).to_be_visible(timeout=30000)
            expect(page.locator(".note-passage").first).to_be_visible()
            page.locator(".note-pin").click()
            expect(page.get_by_label("笔记内容")).to_have_value("复读此段时比较实验条件。")
            expect(page.get_by_label("笔记字号")).to_have_value("18")
            page.screenshot(path=str(output / "note.png"))
            page.get_by_role("button", name="收起", exact=True).click()
            painted = page.locator(".reading-mark-stroke").first.bounding_box()
            page.mouse.click(painted["x"] + painted["width"] / 2, painted["y"] + painted["height"] / 2)
            page.locator(".mark-delete[data-open=true]").click()
            expect(page.locator(".reading-mark-stroke")).to_have_count(0)
            passage = page.locator(".note-passage").first.bounding_box()
            pin = page.locator(".note-pin").bounding_box()
            left = max(0, min(pin["x"], passage["x"]) - 18)
            page.screenshot(path=str(output / "note-anchor.png"), clip={
                "x": left, "y": max(0, passage["y"] - 30),
                "width": max(pin["x"] + pin["width"], passage["x"] + passage["width"]) - left + 16,
                "height": passage["height"] + 65,
            })
            page.get_by_role("button", name="设置", exact=True).first.click()
            expect(page.get_by_role("radio", name="免费本地模型", exact=False)).to_be_checked()
            page.screenshot(path=str(output / "settings.png"))
            page.keyboard.press("Escape")
            page.get_by_role("button", name="文本翻译", exact=True).click()
            editor = page.locator("#manual-source")
            editor.fill("Water boils when heated.")
            editor.press("Control+Enter")
            result = page.locator('section[aria-label="文本翻译"] .whitespace-pre-wrap')
            expect(result).to_be_visible(timeout=90000)
            assert any("\u4e00" <= c <= "\u9fff" for c in result.inner_text())
            print("Packaged desktop, offline result:", result.inner_text())
    print("PASS: native PDF import, persistent PDF index and highlight across full restart, offline translation without a key")


if __name__ == "__main__":
    main()
