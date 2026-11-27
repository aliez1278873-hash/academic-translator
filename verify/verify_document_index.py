"""Exercise the PDF index in Chromium, including a full restart of its temporary profile."""

import os
import io
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont

from verify_desktop_redesign import CHROME, ROOT, install_api_mocks


def main():
    url = os.environ.get("REDESIGN_URL", "http://127.0.0.1:5192")
    errors = []
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        folder = Path(temp)
        profile = folder / "browser"
        source = (ROOT / "sample.pdf").read_bytes()
        name = "A study of attention.pdf"
        first = folder / name
        first.write_bytes(source + b"\n%edition 1\n")
        second = folder / "editions" / name
        second.parent.mkdir()
        second.write_bytes(source + b"\n%edition 2\n")

        def launch():
            context = pw.chromium.launch_persistent_context(str(profile), executable_path=CHROME,
                headless=True, viewport={"width": 1250, "height": 820})
            page = context.pages[0]
            page.on("pageerror", lambda err: errors.append(str(err)))
            install_api_mocks(page, [])
            page.goto(url, wait_until="networkidle")
            return context, page

        context, page = launch()
        panel = page.get_by_role("region", name="最近打开的 PDF")
        open_entry = panel.get_by_role("button", name="打开 " + name, exact=True)
        page.locator("#open-pdf-input").set_input_files(first)
        expect(open_entry).to_have_count(1)
        expect(page.locator(".textLayer span").first).to_be_visible()
        page.locator("#open-pdf-input").set_input_files(second)
        expect(open_entry).to_have_count(2)
        page.locator("#open-pdf-input").set_input_files(first)
        expect(open_entry.first).to_be_enabled()
        expect(open_entry).to_have_count(2)
        context.close()
        first.unlink()
        second.unlink()

        context, page = launch()
        panel = page.get_by_role("region", name="最近打开的 PDF")
        row = panel.get_by_role("button", name="打开 " + name, exact=True)
        expect(row).to_have_count(2)
        row.first.click()
        expect(page.locator(".textLayer span").first).to_be_visible()
        expect(row.first).to_have_attribute("aria-current", "true")
        for appearance in ("温暖书房", "简洁科研"):
            page.get_by_role("button", name=appearance, exact=True).click()
            expect(row.first).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 780})
        page.get_by_role("button", name="最近打开", exact=True).click()
        expect(panel).to_be_visible()
        assert panel.bounding_box()["x"] + panel.bounding_box()["width"] <= 390
        delete = panel.get_by_role("button", name="从索引移除 " + name, exact=True)
        delete.first.click()
        expect(row).to_have_count(1)
        expect(page.locator(".textLayer span").first).to_be_visible()
        page.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        context.close()

        context, page = launch()
        expect(page.get_by_role("region", name="最近打开的 PDF").get_by_role("button", name="打开 " + name, exact=True)).to_have_count(1)
        stream = io.BytesIO()
        cjk = canvas.Canvas(stream)
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        cjk.setFont("STSong-Light", 14)
        cjk.drawString(50, 600, "中文阅读标记")
        cjk.save()
        page.locator("#open-pdf-input").set_input_files({"name": "cjk.pdf", "mimeType": "application/pdf", "buffer": stream.getvalue()})
        expect(page.locator(".textLayer").get_by_text("中文阅读标记")).to_be_visible()
        stream = io.BytesIO()
        secured = canvas.Canvas(stream, encrypt="test-reader")
        secured.drawString(50, 600, "Encrypted paper")
        secured.save()
        page.locator("#open-pdf-input").set_input_files({"name": "encrypted.pdf", "mimeType": "application/pdf", "buffer": stream.getvalue()})
        password = page.get_by_label("PDF 打开密码")
        password.fill("test-reader")
        page.get_by_role("button", name="解锁文献").click()
        expect(page.locator(".textLayer").get_by_text("Encrypted paper")).to_be_visible()
        encrypted_row = page.get_by_role("button", name="打开 encrypted.pdf", exact=True)
        expect(encrypted_row).to_be_enabled()
        page.reload()
        encrypted_row.click()
        expect(password).to_be_visible()
        context.close()
        assert not errors, errors
    print("PASS: import, content deduplication, same-name editions, restart, independent copy, appearances, compact index and removal")


if __name__ == "__main__":
    main()
