"""Run against a local-model web build (EXCERPT_URL) and the unpacked Electron build.
Both profiles are temporary. This test writes to the system clipboard and pastes via Ctrl+V.
"""
import io
import os
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen import canvas
from verify_desktop_redesign import CHROME, nav
from verify_packaged_reading import open_reader

NAME = 'Reader study.pdf'
REPEAT = 'Water absorbs heat.'
TITLE = 'Heat transfer study'


def paper(edition):
    buffer = io.BytesIO()
    doc = canvas.Canvas(buffer, pagesize=(420, 330), invariant=True, pageCompression=0)
    doc.setTitle(TITLE)
    doc.drawString(30, 275, REPEAT)
    doc.drawString(30, 200, REPEAT)
    doc.showPage()
    doc.drawString(30, 250, f'Sample {edition} was measured twice.')
    doc.save()
    return buffer.getvalue()


def select(page, text, occurrence=0):
    span = page.locator('.textLayer span').filter(has_text=text).nth(occurrence)
    span.scroll_into_view_if_needed()
    span.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    span.evaluate("""el => {
        const range = new Range(); range.selectNodeContents(el);
        getSelection().removeAllRanges(); getSelection().addRange(range);
        el.dispatchEvent(new PointerEvent('pointerup', {bubbles:true}));
    }""")
    expect(page.get_by_role('toolbar', name='选区操作')).to_be_visible()


def note(page, source, content):
    select(page, source)
    page.get_by_role('button', name='笔记', exact=True).click()
    page.get_by_label('笔记内容').fill(content)
    page.get_by_role('button', name='保存笔记').click()
    expect(page.get_by_role('dialog', name='选段笔记')).to_have_count(0)


def translate(page, index):
    select(page, REPEAT, index)
    page.get_by_role('button', name='翻译', exact=True).click()
    popup = page.get_by_role('dialog', name='翻译结果')
    expect(popup.get_by_text('重新翻译', exact=True)).to_be_visible(timeout=90000)
    result = popup.locator('.whitespace-pre-wrap').first.inner_text()
    page.keyboard.press('Escape')
    return result


def copy_and_paste(page):
    page.get_by_role('button', name='复制阅读摘录').click()
    expect(page.get_by_role('button', name='复制阅读摘录', exact=True)).to_be_enabled(timeout=90000)
    expect(page.get_by_text('已复制 3 条阅读摘录。').last).to_be_visible()
    nav(page, '文本翻译').click()
    editor = page.locator('textarea[data-manual-input]')
    editor.fill('')
    editor.press('Control+v')
    value = editor.input_value()
    nav(page, '阅读').click()
    return value


def exercise(page, label):
    requests = []
    page.on('request', lambda r: requests.append(r.url) if '/api/translate' in r.url else None)
    docs = [paper('A'), paper('B')]
    size = max(map(len, docs))
    docs = [data.ljust(size, b' ') for data in docs]
    assert docs[0] != docs[1]
    expected = {}
    for edition, data in zip('AB', docs):
        source = f'Sample {edition} was measured twice.'
        page.locator('#open-pdf-input').set_input_files(dict(name=NAME, mimeType='application/pdf', buffer=data))
        expect(page.locator('.textLayer span').filter(has_text=source)).to_be_attached(timeout=30000)
        if edition == 'A':
            # Simulate an upgrade with an ambiguous old translation of the same sentence.
            page.evaluate("""entry => new Promise((resolve, reject) => {
                const req = indexedDB.open('keyval-store');
                req.onerror = () => reject(req.error);
                req.onsuccess = () => {
                    const db = req.result;
                    const tx = db.transaction('keyval', 'readwrite');
                    tx.objectStore('keyval').put([entry], 'academic-translator-history-v1');
                    tx.oncomplete = () => { db.close(); resolve(); };
                    tx.onabort = () => reject(tx.error);
                };
            })""", dict(id='legacy', docKey=f'{NAME}::{size}', docName=NAME, pageNumber=1,
                        createdAt=1, source='pdf', sourceText=REPEAT, translation='归属未确定的旧译文'))
        page.get_by_role('button', name='复制阅读摘录').click()
        expect(page.get_by_text('当前文献暂无阅读摘录').last).to_be_visible()
        # Save page two first to verify physical page order rather than insertion order.
        n2 = f'{edition} 组有两次测量，复核时分别记录。'
        note(page, source, n2)
        t2 = translate(page, 1)
        select(page, REPEAT, 1)
        page.get_by_role('button', name='薄荷绿标记').click()
        expect(page.locator('.reading-mark-stroke').first).to_be_attached()
        t1 = translate(page, 0)
        page.get_by_role('button', name='放大', exact=True).click()
        n1 = f'{edition} 组的第一处说明，引用时保留上下文。'
        note(page, REPEAT, n1)
        expected[edition] = (f'# {TITLE}\n\n## 第 1 页\n\n**原文**\n\n{REPEAT}\n\n**译文**\n\n{t1}\n\n'
                             f'**笔记**\n\n{n1}\n\n---\n\n**原文**\n\n{REPEAT}\n\n**译文**\n\n{t2}\n\n'
                             f'## 第 2 页\n\n**原文**\n\n{source}\n\n**笔记**\n\n{n2}\n')
        before = len(requests)
        actual = copy_and_paste(page)
        # The page-two note now receives its own translation on first export.
        original_note = f'**原文**\n\n{source}\n\n**笔记**'
        assert f'**原文**\n\n{source}\n\n**译文**\n\n' in actual, (label,edition,repr(actual))
        begin = actual.index(f'**原文**\n\n{source}\n\n**译文**\n\n') + len(f'**原文**\n\n{source}\n\n**译文**\n\n')
        new_translation = actual[begin:actual.index('\n\n**笔记**', begin)]
        assert new_translation.strip() and len(requests) == before + 1
        expected[edition] = expected[edition].replace(original_note, f'**原文**\n\n{source}\n\n**译文**\n\n{new_translation}\n\n**笔记**')
        assert actual == expected[edition], (label, edition, repr(actual), repr(expected[edition]))
        assert copy_and_paste(page) == actual and len(requests) == before + 1
    page.reload()
    page.locator('#open-pdf-input').set_input_files(dict(name=NAME, mimeType='application/pdf', buffer=docs[0]))
    expect(page.locator('.textLayer span').filter(has_text='Sample A')).to_be_attached(timeout=30000)
    assert copy_and_paste(page) == expected['A']
    page.evaluate("""() => {
        Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error()}}});
        document.execCommand=()=>false;
    }""")
    page.get_by_role('button', name='复制阅读摘录').click()
    expect(page.get_by_label('待复制的 Markdown')).to_have_value(expected['A'])
    print(f'{label} PASS: two PDFs of {size} bytes, three excerpts each, identical text, zoom, reload, clipboard and failure.')
    return expected['A']


def main():
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME)
        page = browser.new_page(viewport={'width':1400,'height':900})
        page.goto(os.environ['EXCERPT_URL'])
        web = exercise(page, 'Web')
        browser.close()
        with open_reader(pw, Path(temp)) as page:
            desktop = exercise(page, 'Electron')
        assert web == desktop
        print(desktop)


if __name__ == '__main__':
    main()
