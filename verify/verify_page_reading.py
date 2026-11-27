"""Real clipboard, scroll restoration, stop/resume and persistent page cache on both clients."""
import json, os, sys, subprocess, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from verify_packaged_reading import open_reader, EXE
from verify_desktop_redesign import CHROME
root=Path(__file__).resolve().parents[1]
out=root/'verify/optimization/page-reading'
out.mkdir(parents=True,exist_ok=True)
papers=Path.home()/'Desktop/文献阅读'
cases=[('single','2005.14165v4.pdf',3),('double','Deep Residual Learning for Image Recognition.pdf',1),('math','Attention_Is_All_You_Need.pdf',4)]

def exercise(p,kind):
    requests=[]
    p.on('request',lambda r:requests.append(r.post_data_json) if '/api/translate' in r.url and r.method=='POST' else None)
    for tag,name,page in cases:
        p.locator('#open-pdf-input').set_input_files(papers/name)
        expect(p.locator('header span.truncate').filter(has_text=name)).to_be_attached()
        el=p.locator(f'[data-page-number="{page}"]')
        el.evaluate("e=>e.scrollIntoView({behavior:'instant',block:'start'})")
        expect(p.get_by_label('跳转到页码')).to_have_value(str(page))
        p.wait_for_timeout(450)
        scroller=p.locator('[data-reader-root] div.h-full.overflow-auto').first
        y=scroller.evaluate('e=>e.scrollTop')
        page_width=el.bounding_box()['width']
        start=len(requests)
        tick=time.perf_counter()
        p.get_by_role('button',name='本页双语',exact=True).click()
        pane=p.get_by_role('region',name='本页双语稿')
        expect(pane.locator('[lang="zh-CN"]').first).to_be_visible(timeout=120000)
        first=time.perf_counter()-tick
        expect(pane.get_by_text('停止生成')).to_have_count(0,timeout=350000)
        total=time.perf_counter()-tick
        rows=pane.locator('article').evaluate_all("""rs=>rs.map(r=>({en:[...r.querySelector('[lang=en]').childNodes].map(n=>n.alt||n.textContent).join(''),zh:r.querySelector('[lang=zh-CN]')?.textContent,images:r.querySelector('[lang=en]').querySelectorAll('img').length,failed:!!r.querySelector('button')}))""")
        english=[r['en'] for r in rows]
        if tag=='single':
            assert len(rows)==7 and english[0]=='1 Introduction' and english[-1].startswith('Figure 1.1')
        if tag=='double':
            assert english[0].startswith('Deep Residual Learning') and len(rows)==15
            figure=next(i for i,v in enumerate(english) if v.startswith('Figure 1.'))
            assert english[figure-1].startswith('1http') and english[figure+1].startswith('greatly benefited')
        if tag=='math':
            eq=next(r for r in rows if r['en'].startswith('Attention(Q'))
            assert 'softmax' in eq['en'] and 'QK^T' in eq['en'] and not eq.get('zh') and eq['images']==1,eq
            assert any('divide each by sqrt(d_k)' in v for v in english)
            assert any('factor of 1 / sqrt(d_k)' in v for v in english)
        (out/f'{kind}-{tag}.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1),encoding='utf8')
        pane.screenshot(path=out/f'{kind}-{tag}.png')
        pane.get_by_text('复制本页双语稿').click()
        p.evaluate("()=>{const t=document.createElement('textarea');t.id='paste-test';document.body.append(t);t.focus()}")
        ed=p.locator('#paste-test');ed.press('Control+v');text=ed.input_value();ed.evaluate('e=>e.remove()')
        assert name in text and f'第 {page} 页' in text
        (out/f'{kind}-{tag}.md').write_text(text,encoding='utf8')
        pane.get_by_text('返回 PDF').click()
        expect(p.get_by_label('跳转到页码')).to_have_value(str(page))
        assert abs(el.bounding_box()['width']-page_width)<1
        assert abs(scroller.evaluate('e=>e.scrollTop')-y)<2
        generated=len(requests)-start
        p.get_by_role('button',name='本页双语',exact=True).click()
        expect(pane.get_by_text('停止生成')).to_have_count(0,timeout=60000)
        count=len(requests)-start-generated
        stats=dict(client=kind,page=tag,entries=len(rows),failed=sum(r['failed'] for r in rows),first=round(first,2),total=round(total,2),generated=generated,reopened=count)
        assert not stats['failed'] and count==0,stats
        print(stats,flush=True)
        (out/f'{kind}-{tag}-metrics.json').write_text(json.dumps(stats),encoding='utf8')
        pane.get_by_text('返回 PDF').click()
    # Fresh page with no frontend translations; stop after first translated paragraph.
    el=p.locator('[data-page-number="2"]');el.evaluate("e=>e.scrollIntoView({behavior:'instant',block:'start'})")
    expect(p.get_by_label('跳转到页码')).to_have_value('2')
    p.get_by_text('本页双语',exact=True).click()
    expect(pane.locator('[lang="zh-CN"]').first).to_be_visible(timeout=120000)
    pane.get_by_text('停止生成').click()
    expect(pane.get_by_text('继续生成')).to_be_visible()
    first_text=requests[-2]['text']; n=len(requests)
    pane.get_by_text('继续生成').click()
    expect(pane.get_by_text('停止生成')).to_have_count(0,timeout=350000)
    assert first_text not in [r['text'] for r in requests[n:]]
    print(kind,'stop/resume PASS',flush=True)
    pane.get_by_text('返回 PDF').click()
    p.get_by_text('复制阅读摘录',exact=True).click()
    expect(p.get_by_text('当前文献暂无阅读摘录')).to_be_visible()
    # Switch while extraction/translation is active, then open a textless PDF.
    from reportlab.pdfgen.canvas import Canvas
    with tempfile.TemporaryDirectory() as scan_dir:
        path=Path(scan_dir)/'scan.pdf'
        c=Canvas(str(path));c.line(30,40,200,200);c.save()
        p.get_by_label('跳转到页码').fill('1')
        p.get_by_text('本页双语',exact=True).click()
        p.locator('#open-pdf-input').set_input_files(path)
        expect(p.locator('header span.truncate').filter(has_text='scan.pdf')).to_be_attached()
        expect(pane).to_have_count(0)
        n=len(requests)
        p.get_by_text('本页双语',exact=True).click()
        expect(pane.get_by_role('status').last).to_contain_text('没有可提取文字')
        assert n==len(requests) and pane.locator('article').count()==0
        print(kind,'scan, isolation and document switch PASS',flush=True)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp,sync_playwright() as pw:
        d=Path(temp)
        if 'desktop' not in sys.argv:
            backend=root/'academic-translator/backend'
            env={**os.environ,'FRONTEND_DIR':str(root/'academic-translator/frontend/dist'),'DEEPSEEK_API_KEY':'','PERSIST_API_KEY':'0','KEY_STORE_FILE':str(d/'key.json')}
            proc=subprocess.Popen([backend/'.venv/Scripts/python.exe','-c',"import mimetypes;mimetypes.add_type('application/javascript','.mjs');import app.config as cfg;cfg._load_env_files=lambda:None;import desktop_launcher as d;raise SystemExit(d.main())",'--port-file',d/'port'],cwd=backend,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                for _ in range(600):
                    if (d/'port').exists():break
                    time.sleep(.1)
                b=pw.chromium.launch(executable_path=CHROME)
                p=b.new_page(viewport={'width':1320,'height':880})
                p.goto('http://127.0.0.1:'+(d/'port').read_text().strip())
                exercise(p,'web');b.close()
            finally:proc.terminate();proc.wait()
        if 'web' not in sys.argv:
            with open_reader(pw,d) as p:exercise(p,'desktop')
