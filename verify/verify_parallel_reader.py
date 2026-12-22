"""Verify the shipping viewer with a real local model and Grad-CAM v4."""
import argparse
import json
import re
import tempfile
import time
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from verify_desktop_redesign import CHROME
from verify_packaged_reading import open_reader
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from PIL import Image


def center_original(page, page_number):
    number = page.get_by_label("跳转到页码")
    number.fill(str(page_number))
    sheet = page.locator(f'.pdf-page[data-page-number="{page_number}"]')
    expect(sheet.locator(".textLayer span").first).to_be_visible(timeout=60000)
    sheet.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_timeout(550)
    expect(number).to_have_value(str(page_number))
    return sheet


def exercise(page, pdf, out, capture=True):
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    def record(req):
        if req.url.endswith("/translate/layout-block"):
            body = req.post_data_json
            assert body["engine"] == "local" and not ({"pdf", "image", "data"} & body.keys())
            requests.append(body)
    page.on("request", record)
    page.locator("#open-pdf-input").set_input_files(pdf)
    number = page.get_by_label("跳转到页码")
    sheet = center_original(page, 4)
    scroll = page.locator("[data-reader-scroll]")
    entry = sheet.bounding_box()["y"]
    expect(number).to_have_value("4")
    start = time.perf_counter()
    page.get_by_role("button", name="正文翻译", exact=True).click()
    right = sheet.locator("..").locator(".translation-paper")
    expect(right.locator("section").first).to_contain_text(re.compile(r"[\u3400-\u9fff]"), timeout=60000)
    page.wait_for_function("""()=>Array.from(document.querySelectorAll('[data-block^="p4b"]'))
      .some(el=>el.querySelector('dialog') && !el.querySelector('.segment-pending'))""", timeout=90000)
    first_ms = round((time.perf_counter()-start)*1000)
    expect(right.locator("section")).to_have_count(8)
    expect(right.locator("section dialog")).to_have_count(8, timeout=60000)
    full_ms = round((time.perf_counter()-start)*1000)
    expect(right.locator('[data-role=footnote]')).to_contain_text(re.compile(r"[\u3400-\u9fff]"))
    assert requests and any("[[F" in body["text"] for body in requests)
    assert all(set(body) <= {"text","engine","source","context_before","context_after","protect_formulas","api_timeout_seconds"}
               for body in requests)
    expect(number).to_have_value("4")
    viewport = scroll.bounding_box()
    bounds = sheet.bounding_box()
    assert bounds["y"] <= viewport["y"] + viewport["height"] / 3 <= bounds["y"] + bounds["height"]
    if capture:
        page.screenshot(path=out/"reading.png")
        before_resize = page.viewport_size
        page.set_viewport_size({**before_resize, "width": before_resize["width"] - 190})
        expect(number).to_have_value("4")
        expect(right.locator("section dialog")).to_have_count(8)
        page.set_viewport_size(before_resize)
    right.locator('[data-block=p4b5]').click(position={"x": 2, "y": 3})
    expect(sheet.locator(".source-location")).to_be_visible()
    page.get_by_role("button", name="放大", exact=True).click()
    expect(right.locator("section dialog")).to_have_count(8)
    number.fill("6")
    expect(number).to_have_value("6")
    page.wait_for_function("""() => {
        const scroll = document.querySelector('[data-reader-scroll]');
        const target = document.querySelector('.pdf-page[data-page-number="6"]');
        return scroll && target && Math.abs(target.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 8) < 3;
    }""")
    page.get_by_role("button", name="退出对照").click()
    expect(page.locator(".translation-slot")).to_have_count(0)
    page.wait_for_timeout(600)
    assert abs(sheet.bounding_box()["y"]-entry)<4, (entry,sheet.bounding_box()["y"],scroll.evaluate("e=>e.scrollTop"))
    # A ready page can be reopened without issuing another translation for its text.
    requests.clear()
    start=time.perf_counter()
    page.get_by_role("button", name="正文翻译", exact=True).click()
    expect(right.locator("section dialog")).to_have_count(8, timeout=15000)
    cached_ms=round((time.perf_counter()-start)*1000)
    assert not any("Grad-CAM overview" in q["text"] or "A drawback" in q["text"] for q in requests)
    page.get_by_role("button", name="退出对照").click()
    assert not errors, errors
    timings={"first_block_ms":first_ms,"complete_page_ms":full_ms,"cached_page_ms":cached_ms}
    (out/"timing.json").write_text(json.dumps(timings,indent=2),encoding="utf-8")
    print(timings,flush=True)
    check_mixed_document(page)
    page.remove_listener("request",record)


def check_mixed_document(page):
    # Exercise page-level detection inside a password-protected, mixed PDF.
    data=io.BytesIO()
    c=canvas.Canvas(data,pagesize=(420,540))
    c.drawImage(ImageReader(Image.new("RGB",(60,80),"#aaa")),0,0,420,540)
    c.drawString(185,15,"1")
    c.showPage()
    c.drawString(45,455,"An encoded equation uses x = 12 in this sentence.")
    c.drawString(45,420,"Table 1. Results by group")
    for y, row in [(398,("Category","Measure")),(380,("Alpha","12")),(362,("Beta","24"))]:
        for x,cell in zip((45,220),row):
            c.drawString(x,y,cell)
    c.drawString(45,300,"References")
    c.drawString(45,280,"[1] A. Author. An example reference. 2020.")
    c.showPage()
    c.drawString(45,450,"[2] Second Author. Another publication. 2021.")
    c.save()
    reader=PdfReader(io.BytesIO(data.getvalue()))
    writer=PdfWriter()
    for i,sheet in enumerate(reader.pages):
        if i==1:
            sheet.rotate(90)
            sheet.cropbox.lower_left=(10,15)
        writer.add_page(sheet)
    writer.encrypt("paper-proof")
    payload=io.BytesIO()
    writer.write(payload)
    page.locator("#open-pdf-input").set_input_files({"name":"mixed.pdf","mimeType":"application/pdf","buffer":payload.getvalue()})
    page.get_by_label("PDF 打开密码").fill("paper-proof")
    page.get_by_role("button",name="解锁文献").click()
    expect(page.locator(".nav-document")).to_contain_text("mixed.pdf")
    expect(page.locator('.pdf-page[data-page-number="1"] canvas').first).to_be_visible()
    page.get_by_role("button",name="正文翻译",exact=True).click()
    expect(page.get_by_text(re.compile("第 1 页需先 OCR"))).to_be_visible()
    page.get_by_label("跳转到页码").fill("2")
    right=page.locator('.pdf-page[data-page-number="2"]').locator("..").locator(".translation-paper")
    expect(right.locator("section dialog")).to_have_count(2,timeout=60000)
    expect(right.locator('section[data-role="caption"]')).to_have_count(1)
    expect(right.locator(".inline-formula").first).to_have_attribute("aria-label","x = 12")
    page.get_by_label("跳转到页码").fill("3")
    last=page.locator('.pdf-page[data-page-number="3"]').locator("..").locator(".translation-paper")
    expect(last).to_be_visible()
    expect(last.locator("section")).to_have_count(0)
    page.get_by_role("button",name="退出对照").click()
    print("PASS encrypted import, scanned page, rotated crop, inline math, table cells and references",flush=True)


def check_online_retry(page):
    # Exercise the API-mode UI against deterministic responses; keep the test offline.
    page.evaluate("""()=>localStorage.setItem('academic-translator-settings-v1',
      JSON.stringify({translationEngine:'api',enableCache:false}))""")
    page.reload()
    data=io.BytesIO()
    c=canvas.Canvas(data,pagesize=(420,540))
    c.drawString(40,445,"The first paragraph can be translated immediately.")
    c.drawString(40,360,"The second paragraph contains a parameter x = 3.")
    c.save()
    calls=[]
    def reply(route):
        q=route.request.post_data_json
        assert q["engine"]=="api"
        failed="second paragraph" in q["text"] and not any("second paragraph" in s for s in calls)
        calls.append(q["text"])
        if failed:
            route.fulfill(status=504,json={"code":"upstream_timeout","message":"翻译请求超时","retryable":True})
        else:
            ids=[int(n) for n in re.findall(r"\[\[F(\d+)\]\]",q["text"])]
            route.fulfill(json={"parts":["段落译文",*ids],"engine":"api","model":"fixture"})
    page.route("**/api/translate/layout-block",reply)
    page.locator("#open-pdf-input").set_input_files({"name":"retry.pdf","mimeType":"application/pdf","buffer":data.getvalue()})
    expect(page.locator(".nav-document")).to_contain_text("retry.pdf")
    page.get_by_role("button",name="正文翻译",exact=True).click()
    right=page.locator(".translation-paper")
    retry=right.get_by_role("button",name="重试",exact=True)
    expect(retry).to_have_attribute("title","翻译请求超时")
    expect(right.locator("section dialog")).to_have_count(1)
    expect(page.locator(".pdf-page .textLayer span").first).to_be_visible()
    retry.click()
    expect(right.locator("section dialog")).to_have_count(2)
    assert len(calls)==3 and calls[1]==calls[2]
    page.get_by_role("button",name="退出对照").click()
    print("PASS API-mode timeout, isolated retry and formula reinsertion",flush=True)


def check_packaged_api(pw, exe, out):
    # Test the complete Electron -> Python -> upstream -> formula crop round trip.
    # The first upstream response deliberately loses a formula.
    inputs = []

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/chat/completions":
                self.send_error(404)
                return
            prompt = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"][-1]["content"]
            inputs.append(prompt)
            selected = prompt.split("【待翻译文本】\n", 1)[1].split("\n\n", 1)[0]
            tokens = re.findall(r"\[\[KEEP:\d+\]\]", selected)
            value = "公式缺失" if len(inputs) == 1 else "译句使用" + "".join(tokens) + "。"
            payload = json.dumps({"choices": [{"message": {"content": value}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Upstream) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory(dir=out, ignore_cleanup_errors=True) as profile:
                with open_reader(pw, Path(profile), exe=exe, mock_api_port=server.server_port) as page:
                    page.get_by_role("button", name="设置", exact=True).first.click()
                    api = page.get_by_role("radio", name=re.compile("DeepSeek API"))
                    api.check()
                    expect(api).to_be_checked()
                    page.get_by_role("button", name="关闭设置").click()
                    data = io.BytesIO()
                    c = canvas.Canvas(data, pagesize=(420, 540))
                    c.drawString(45, 420, "This paragraph introduces the parameter x = 12 in the equation.")
                    c.save()
                    page.locator("#open-pdf-input").set_input_files({"name": "formula.pdf", "mimeType": "application/pdf", "buffer": data.getvalue()})
                    page.get_by_role("button", name="正文翻译", exact=True).click()
                    paper = page.locator(".translation-paper")
                    retry = paper.get_by_role("button", name="重试", exact=True)
                    expect(retry).to_be_visible(timeout=20000)
                    retry.click()
                    expect(paper.locator("section")).to_contain_text("译句使用", timeout=30000)
                    expect(paper.locator(".inline-formula").first).to_have_attribute("aria-label", "x = 12")
                    assert len(inputs) == 2 and inputs[0] == inputs[1]
        finally:
            server.shutdown()
    print("PASS packaged API path, dropped formula rejection, retry and crop reinsertion", flush=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf",type=Path)
    parser.add_argument("--url",default="http://127.0.0.1:8000")
    parser.add_argument("--desktop-exe",type=Path)
    parser.add_argument("--out",type=Path,default=Path("run-tmp/parallel-reader"))
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        if args.desktop_exe:
            with tempfile.TemporaryDirectory(dir=args.out,ignore_cleanup_errors=True) as profile:
                with open_reader(pw,Path(profile),exe=args.desktop_exe.resolve()) as page:
                    exercise(page,args.pdf,args.out,capture=False)
            check_packaged_api(pw, args.desktop_exe.resolve(), args.out)
        else:
            with pw.chromium.launch(executable_path=CHROME) as browser:
                page=browser.new_page(viewport={"width":1480,"height":850},service_workers="block")
                page.goto(args.url)
                exercise(page,args.pdf,args.out)
                check_online_retry(page)
