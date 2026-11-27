"""Clipboard acceptance test with a real local backend/model and a loopback-only API double."""
import io
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen import canvas
from verify_desktop_redesign import CHROME, nav

PROJECT = Path(__file__).resolve().parents[1] / 'academic-translator'
TARGET = 'Water absorbs heat.'
PARAGRAPH = 'The apparatus was calibrated. ' + TARGET + ' We repeated the experiment.'
UPGRADE = 'Copper conducts heat.'
FALLBACK = 'Insulation reduces heat loss.'
FAIL = 'A fourth sample was tested.'
NOTE = '记录水吸热这一句。'
API_TARGET = '水会吸收热量。'


class Upstream(BaseHTTPRequestHandler):
    prompts = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        prompt = body['messages'][-1]['content']
        assert self.headers['Authorization'] == 'Bearer sk-loopback-export-test'
        self.prompts.append(prompt)
        if FALLBACK in prompt:
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        time.sleep(.25)
        answer = API_TARGET if TARGET in prompt else '铜可以导热。'
        data = json.dumps({'choices': [{'message': {'content': answer}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def exercise(page, url):
    buf = io.BytesIO()
    doc = canvas.Canvas(buf, pagesize=(540, 440))
    doc.setTitle('Heat transfer')
    for n, line in enumerate([PARAGRAPH, UPGRADE, FALLBACK, FAIL]):
        doc.drawString(20, 390 - 60 * n, line)
    doc.save()
    pdf = dict(name='Heat.pdf', mimeType='application/pdf', buffer=buf.getvalue())
    calls = []
    page.on('request', lambda r: calls.append(r.post_data_json) if '/api/translate' in r.url else None)

    def open_pdf():
        page.locator('#open-pdf-input').set_input_files(pdf)
        expect(page.locator('.textLayer span').first).to_be_visible(timeout=30000)

    def select(quote):
        span = page.locator('.textLayer span').filter(has_text=quote).first
        span.scroll_into_view_if_needed()
        span.evaluate("""(el,q) => {
            const i=el.textContent.indexOf(q), r=new Range();
            r.setStart(el.firstChild,i); r.setEnd(el.firstChild,i+q.length);
            getSelection().removeAllRanges(); getSelection().addRange(r);
            el.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}));
        }""", quote)
        expect(page.get_by_role('toolbar', name='选区操作')).to_be_visible()

    def lookup(quote):
        select(quote)
        page.get_by_role('button', name='翻译', exact=True).click()
        popup = page.get_by_role('dialog', name='翻译结果')
        expect(popup.get_by_text('重新翻译', exact=True)).to_be_visible(timeout=90000)
        page.keyboard.press('Escape')

    def mark(quote):
        select(quote)
        page.get_by_role('button', name='薄荷绿标记').click()
        expect(page.get_by_role('toolbar', name='选区操作')).to_have_count(0)

    def preference(enabled=None):
        page.get_by_role('button', name='设置', exact=True).first.click()
        dialog = page.get_by_role('dialog', name='设置')
        checkbox = dialog.get_by_role('checkbox', name='导出阅读摘录时附上译文', exact=False)
        old = checkbox.is_checked()
        if enabled is not None:
            checkbox.set_checked(enabled)
        dialog.get_by_role('button', name='完成', exact=True).click()
        return old

    def export(count, missing=0, check_progress=False):
        btn = page.get_by_role('button', name='复制阅读摘录', exact=True)
        btn.click()
        if check_progress:
            expect(page.get_by_role('button', name=f'正在补译 0/{count}')).to_be_disabled()
        expect(btn).to_be_enabled(timeout=90000)
        message = f'已复制 {count} 条阅读摘录。' + (f'{missing} 条未能补译，已保留原文和笔记。' if missing else '')
        expect(page.get_by_text(message, exact=True).last).to_be_visible()
        nav(page, '文本翻译').click()
        editor = page.locator('textarea[data-manual-input]')
        editor.fill('')
        editor.press('Control+v')
        text = editor.input_value()
        nav(page, '阅读').click()
        return text

    page.goto(url)
    assert preference()
    open_pdf()
    lookup('apparatus')
    lookup(PARAGRAPH)
    mark(TARGET)
    select(TARGET)
    page.get_by_role('button', name='笔记', exact=True).click()
    page.get_by_label('笔记内容').fill(NOTE)
    page.get_by_role('button', name='保存笔记').click()
    expect(page.get_by_role('dialog', name='选段笔记')).to_have_count(0)

    before = len(calls)
    first = export(1, check_progress=True)
    expected = f'# Heat transfer\n\n## 第 1 页\n\n**原文**\n\n{TARGET}\n\n**译文**\n\n{API_TARGET}\n\n**笔记**\n\n{NOTE}\n'
    assert first == expected, repr(first)
    assert [(c['engine'], c['text']) for c in calls[before:]] == [('api', TARGET)]
    assert len(Upstream.prompts) == 1 and PARAGRAPH not in Upstream.prompts[0] and 'apparatus' not in Upstream.prompts[0]
    page.reload()
    open_pdf()
    assert export(1) == first and len(calls) == before + 1 and len(Upstream.prompts) == 1
    assert preference(False)
    page.reload()
    assert not preference()
    open_pdf()
    assert export(1) == first.replace(f'**译文**\n\n{API_TARGET}\n\n','') and len(calls) == before + 1
    print('PASS paragraph + lookup, sentence marked and noted: API requests 1/0/0; preference and cache survive reload.')

    preference(True)
    lookup(UPGRADE)
    mark(UPGRADE)
    n = len(calls)
    assert '铜可以导热。' in export(2) and [(c['engine'], c['text']) for c in calls[n:]] == [('api', UPGRADE)]
    assert '铜可以导热。' in export(2) and len(calls) == n + 1
    print('PASS old local history upgraded once.')
    mark(FALLBACK)
    result = export(3)
    assert result.count('**译文（本地模型翻译）**') == 1 and f'{FALLBACK}\n\n**译文（本地模型翻译）**' in result
    mark(FAIL)

    def fail_one(route):
        if route.request.post_data_json['text'] == FAIL:
            route.fulfill(status=503, json={'code':'local_unavailable','message':'test failure','retryable':False})
        else:
            route.continue_()
    page.route('**/api/translate', fail_one)
    n = len(calls)
    partial = export(4, missing=1)
    assert partial.count('**原文**') == 4 and partial.count('**译文') == 3 and NOTE in partial
    assert partial.split(FAIL,1)[1].strip() == '' and TARGET not in [c['text'] for c in calls[n:]]
    print('PASS network fallback labeled; one failed entry preserved, successful API entries reused.')


def main():
    proxy = ThreadingHTTPServer(('127.0.0.1',0), Upstream)
    threading.Thread(target=proxy.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            env = {k:v for k,v in os.environ.items() if k.lower() not in ('all_proxy','http_proxy','https_proxy')}
            env.update(NO_PROXY='127.0.0.1,localhost', DEEPSEEK_BASE_URL=f'http://127.0.0.1:{proxy.server_port}', DEEPSEEK_API_KEY='sk-loopback-export-test',
                       KEY_STORE_FILE=str(folder/'key.json'), PERSIST_API_KEY='0', FRONTEND_DIR=str(PROJECT/'frontend/dist'))
            backend = PROJECT/'backend'
            port = folder/'port'
            proc = subprocess.Popen([str(backend/'.venv/Scripts/python.exe'),'-X','utf8','-c',
                'import app.config as c;c._load_env_files=lambda:None;import desktop_launcher as d;raise SystemExit(d.main())',
                '--port-file',str(port)],cwd=backend,env=env,stdout=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic()+30
                while not port.exists():
                    assert proc.poll() is None and time.monotonic()<deadline
                    time.sleep(.1)
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(executable_path=CHROME)
                    exercise(browser.new_page(viewport={'width':1400,'height':900}), 'http://127.0.0.1:'+port.read_text().strip())
                    browser.close()
            finally:
                proc.terminate()
                proc.wait(timeout=15)
    finally:
        proxy.shutdown()
        proxy.server_close()


if __name__ == '__main__':
    main()
