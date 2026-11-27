"""Exercise line fragment gaps and persistent formatted margin notes in a real PDF."""
import io
import os
import tempfile
from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen import canvas
from verify_desktop_redesign import CHROME, URL, install_api_mocks
from verify_reading_marks import open_pdf


def main():
    data = io.BytesIO()
    doc = canvas.Canvas(data, pagesize=(500, 450))
    doc.setFont("Helvetica", 14)
    doc.drawString(30, 365, "previously.")
    end = 30 + doc.stringWidth("previously.", "Helvetica", 14)
    doc.setFont("Times-Italic", 14)
    doc.drawString(end + 6, 365, "We explicitly")
    doc.drawString(340, 365, "Other column")
    doc.showPage()
    doc.drawString(30, 370, "Next page")
    doc.save()
    with tempfile.TemporaryDirectory() as profile, sync_playwright() as pw:
        def launch():
            ctx = pw.chromium.launch_persistent_context(profile, executable_path=CHROME, headless=True)
            p = ctx.pages[0]
            install_api_mocks(p, [])
            p.goto(os.environ.get("REDESIGN_URL", URL), wait_until="networkidle")
            open_pdf(p, "paper.pdf", data.getvalue())
            return ctx, p

        ctx, p = launch()
        def select_line():
            p.evaluate("""() => {
              const spans = [...document.querySelectorAll('.textLayer span')];
              const start = spans.find(s => s.textContent.includes('previously')).firstChild;
              const end = spans.find(s => s.textContent.includes('Other column')).firstChild;
              const range = new Range(); range.setStart(start,0); range.setEnd(end,end.length);
              getSelection().removeAllRanges(); getSelection().addRange(range);
              end.parentElement.dispatchEvent(new PointerEvent('pointerup', {bubbles:true}));
            }""")
        select_line()
        p.get_by_role("button", name="麦黄标记").click()
        expect(p.locator(".reading-mark-stroke")).to_have_count(2)
        strokes = p.locator(".reading-mark-stroke")
        joined, other = (strokes.nth(i).bounding_box() for i in range(2))
        second_word = p.locator(".textLayer span").filter(has_text="We explicitly").first.bounding_box()
        assert joined["x"] < second_word["x"] < joined["x"] + joined["width"]
        assert other["x"] - joined["x"] - joined["width"] > second_word["height"]
        select_line()
        p.get_by_role("button", name="笔记", exact=True).click()
        p.get_by_label("笔记内容").fill("比较两种残差表达。")
        p.get_by_label("笔记字体").select_option("serif")
        p.get_by_label("笔记字号").select_option("20")
        p.get_by_role("button", name="保存笔记").click()
        expect(p.locator(".note-pin")).to_have_count(1)
        def check_anchor():
            expect(p.locator(".note-passage")).to_have_count(2)
            pin = p.locator(".note-pin").bounding_box()
            first = p.locator(".note-passage").first.bounding_box()
            assert abs(pin["x"] + pin["width"] - first["x"]) < 8, (pin, first)
            assert abs(pin["y"] + pin["height"]/2 - first["y"] - first["height"]/2) < 3
            assert p.locator(".note-passage").first.evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(227, 229, 231)"
        check_anchor()
        p.get_by_role("button", name="放大", exact=True).click()
        p.wait_for_timeout(250)
        check_anchor()
        ctx.close()
        ctx, p = launch()
        check_anchor()
        # Simulate a record created before full selection geometry was stored.
        p.evaluate("""async () => {
          const db = await new Promise(resolve => {
            const req = indexedDB.open('academic-reader-notes'); req.onsuccess = () => resolve(req.result);
          });
          await new Promise((resolve, reject) => {
            const tx = db.transaction('notes','readwrite');
            tx.oncomplete = resolve; tx.onerror = reject;
            const cursor = tx.objectStore('notes').openCursor();
            cursor.onsuccess = () => {
              const row = cursor.result; if (!row) return;
              row.update(row.value.map(({regions, ...old}) => old)); row.continue();
            };
          });
          db.close();
        }""")
        p.reload()
        open_pdf(p, "paper.pdf", data.getvalue())
        check_anchor()
        p.locator(".note-pin").click()
        expect(p.get_by_label("笔记内容")).to_have_value("比较两种残差表达。")
        expect(p.get_by_label("笔记字体")).to_have_value("serif")
        expect(p.get_by_label("笔记字号")).to_have_value("20")
        p.get_by_role("button", name="删除笔记").click()
        expect(p.locator(".note-pin")).to_have_count(0)
        expect(p.locator(".note-passage")).to_have_count(0)
        expect(p.locator(".reading-mark-stroke")).to_have_count(2)
        p.evaluate("""() => {
          const spans = [...document.querySelectorAll('.textLayer span')];
          const a = spans.find(s => s.textContent === 'Other column').firstChild;
          const b = spans.find(s => s.textContent === 'Next page').firstChild;
          const r = new Range(); r.setStart(a,0); r.setEnd(b,b.length);
          getSelection().removeAllRanges(); getSelection().addRange(r);
          b.parentElement.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}));
        }""")
        p.get_by_role("button", name="笔记", exact=True).click()
        p.get_by_label("笔记内容").fill("跨页笔记")
        p.get_by_role("button", name="保存笔记").click()
        for number in [1,2]:
            expect(p.locator(f'[data-page-number="{number}"] .note-passage')).to_have_count(1)
        expect(p.locator(".note-pin")).to_have_count(1)
        right = p.locator('[data-page-number="1"] .note-passage').bounding_box()
        pin = p.locator(".note-pin").bounding_box()
        assert abs(pin["x"] + pin["width"] - right["x"]) < 8
        ctx.close()
    print("PASS: continuous highlight, separate columns, formatted note, restart and removal")


if __name__ == "__main__":
    main()
