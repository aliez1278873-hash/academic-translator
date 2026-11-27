"""Check PDF highlight gestures, geometry, document isolation and on-disk persistence.

With the frontend development server running, run python verify/verify_reading_marks.py.
Set REDESIGN_URL to override the frontend address. No translation service is contacted.
"""

import io
import os
import tempfile

from playwright.sync_api import expect, sync_playwright
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from verify_desktop_redesign import CHROME, URL, install_api_mocks


def fixture(title):
    output = io.BytesIO()
    doc = canvas.Canvas(output, pagesize=(480, 400), invariant=True)
    doc.setTitle(title)
    doc.setFont("Helvetica", 16)
    doc.drawString(35, 320, "Attention weights in the first layer")
    pdfmetrics.registerFont(TTFont("test-chinese", "C:/Windows/Fonts/simhei.ttf"))
    doc.setFont("test-chinese", 16)
    doc.drawString(35, 280, "阅读")
    doc.showPage()
    doc.setFont("Helvetica", 16)
    doc.drawString(35, 345, "Different layers serve different functions")
    doc.save()
    return output.getvalue()


def open_pdf(page, name, pdf):
    page.locator("#open-pdf-input").set_input_files({"name": name, "mimeType": "application/pdf", "buffer": pdf})
    expect(page.locator(".textLayer span").first).to_be_visible()


def drag(page, text):
    target = page.locator(".textLayer span").filter(has_text=text).first
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 1, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 1, y, steps=12)
    page.mouse.up()


def main():
    original = fixture("Original")
    different = fixture("Independent edition")
    first = "Attention weights"
    requests = []
    with tempfile.TemporaryDirectory(prefix="reader-marks-qa-") as profile, sync_playwright() as pw:
        def launch():
            ctx = pw.chromium.launch_persistent_context(profile, executable_path=CHROME, headless=True,
                viewport={"width": 1300, "height": 960}, args=["--disable-background-networking"])
            page = ctx.pages[0]
            install_api_mocks(page, requests)
            page.goto(os.environ.get("REDESIGN_URL", URL), wait_until="networkidle")
            return ctx, page

        ctx, page = launch()
        open_pdf(page, "paper.pdf", original)
        toolbar = page.get_by_role("toolbar", name="选区操作")
        drag(page, first)
        expect(toolbar.get_by_role("button", name="翻译", exact=True)).to_be_visible()
        toolbar.get_by_role("button", name="麦黄标记").click()
        strokes = page.locator(".reading-mark-stroke")
        expect(strokes).to_have_count(1)
        before = strokes.first.bounding_box()
        page.get_by_role("button", name="放大", exact=True).click()
        page.wait_for_function("(width) => document.querySelector('.reading-mark-stroke').getBoundingClientRect().width > width + 1", arg=before["width"])
        page.wait_for_selector(".textLayer span")
        ink = page.locator(".textLayer span").filter(has_text=first).first.bounding_box()
        after = strokes.first.bounding_box()
        assert abs(ink["x"] - after["x"]) < 3 and abs(ink["y"] - after["y"]) < ink["height"] * .4
        drag(page, "阅读")
        expect(toolbar.get_by_role("button", name="翻译", exact=True)).to_have_count(0)
        toolbar.get_by_role("button", name="自选标记颜色").click()
        page.get_by_label("自定义标记颜色").fill("#375caa")
        toolbar.get_by_role("button", name="应用标记").click()
        expect(strokes).to_have_count(2)
        assert strokes.last.evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(55, 92, 170)"
        # Range spanning text layers must paint individual lines inside each page.
        page.evaluate("""() => {
            const spans = [...document.querySelectorAll('.textLayer span')];
            const a = spans.find(el => el.textContent === '阅读').firstChild;
            const b = spans.find(el => el.textContent.startsWith('Different layers')).firstChild;
            const range = new Range(); range.setStart(a, 1); range.setEnd(b, 10);
            getSelection().removeAllRanges(); getSelection().addRange(range);
            b.parentElement.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
        }""")
        toolbar.get_by_role("button", name="天蓝标记").click()
        expect(strokes).to_have_count(4)
        assert page.locator('[data-page-number="2"] .reading-mark-stroke').count() == 1
        assert all(width < .9 for width in strokes.evaluate_all("items => items.map(el => parseFloat(el.style.width) / 100)"))
        page.get_by_role("button", name="切换主题", exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        expect(strokes.first).to_be_visible()
        ctx.close()

        ctx, page = launch()
        open_pdf(page, "renamed.pdf", original)
        strokes = page.locator(".reading-mark-stroke")
        expect(strokes).to_have_count(4)
        open_pdf(page, "renamed.pdf", different)
        expect(strokes).to_have_count(0)
        open_pdf(page, "renamed-again.pdf", original)
        expect(strokes).to_have_count(4)
        # Clicking the painted text, without a gesture, exposes the delete action.
        strokes.first.scroll_into_view_if_needed()
        box = strokes.first.bounding_box()
        page.mouse.click(box["x"] + box["width"] * .5, box["y"] + box["height"] * .5)
        page.locator(".mark-delete[data-open=true]").click()
        expect(strokes).to_have_count(3)
        page.reload(wait_until="networkidle")
        open_pdf(page, "original.pdf", original)
        expect(strokes).to_have_count(3)
        assert not requests, requests
        ctx.close()
        print("PASS: preset/custom, short Chinese, zoom, cross-page, dark theme, browser restart, content identity, persistent delete")


if __name__ == "__main__":
    main()
