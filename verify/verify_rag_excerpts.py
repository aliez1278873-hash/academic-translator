from pathlib import Path
import tempfile
from playwright.sync_api import sync_playwright, expect, TimeoutError as PlaywrightTimeout
from verify_packaged_reading import open_reader
from verify_desktop_redesign import CHROME
from verify_formula_export import setting

ROOT=Path(__file__).resolve().parents[1]
PDF=Path.home()/'Desktop/文献阅读/2005.11401v4.pdf'
OUT=ROOT/'verify/optimization/rag-excerpts'
OUT.mkdir(parents=True,exist_ok=True)

def exercise(p,kind):
    p.locator('#open-pdf-input').set_input_files(PDF)
    calls=[]
    p.on('request',lambda r:calls.append(r.post_data_json['text']) if '/api/translate' in r.url and r.method=='POST' else None)
    def select(n,start,end='',prev=False,until=False):
        layer=p.locator(f'[data-page-number="{n}"]')
        layer.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
        p.wait_for_timeout(450)
        span=layer.locator('.textLayer span').filter(has_text=start)
        span.first.wait_for()
        layer.evaluate("""(el,[start,end,prev,until])=>{
          const s=[...el.querySelectorAll('.textLayer span')].filter(e=>e.textContent.trim());
          let i=s.findIndex((e,k)=>e.textContent.startsWith(start)&&(!prev||s[k-1]?.textContent==='p'));
          if(prev)i--;let j=end?s.findIndex((e,k)=>k>i&&e.textContent.startsWith(end)):i;
          if(until)j--;if(i<0||j<i)throw Error('Invalid range '+[i,j]);
          s[i].scrollIntoView({block:'center',behavior:'instant'});window.ragRange=[s[i],s[j]];
        }""",[start,end,prev,until])
        p.wait_for_timeout(300)
        p.evaluate("""()=>{const [a,b]=ragRange,r=new Range();r.setStart(a.firstChild,0);r.setEnd(b.firstChild,b.firstChild.length);getSelection().removeAllRanges();getSelection().addRange(r);a.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}))}""")
        expect(p.get_by_role('toolbar',name='选区操作')).to_be_visible()
    def note(name):
        p.get_by_role('button',name='笔记',exact=True).click()
        p.get_by_label('笔记内容').fill(name)
        p.get_by_role('button',name='保存笔记').click()
    def paste(label):
        btn=p.get_by_role('button',name='复制阅读摘录',exact=True);btn.click()
        expect(btn).to_be_enabled(timeout=90000)
        p.evaluate("""()=>{document.querySelector('#qa')?.remove();let box=document.createElement('section');box.id='qa';box.style='position:fixed;inset:0;overflow:auto;background:white;color:black;z-index:99999;padding:20px;font:16px Arial';box.innerHTML='<textarea></textarea><article contenteditable=true></article>';document.body.append(box)}""")
        ed=p.locator('#qa textarea');ed.press('Control+v');text=ed.input_value()
        rich=p.locator('#qa article');rich.press('Control+v')
        imgs=rich.locator('img')
        if imgs.count():expect(imgs.first).to_be_visible()
        assert imgs.evaluate_all("a=>a.every(i=>i.complete&&i.naturalWidth>0)")
        (OUT/(kind+'-'+label+'.md')).write_text(text,encoding='utf8')
        rich.screenshot(path=str(OUT/(kind+'-'+label+'.png')))
        count=imgs.count();p.locator('#qa').evaluate('e=>e.remove()')
        print(kind,label,'images',count,'calls',calls,flush=True)
        return text,count
    select(3,'RAG-Sequence','RAG-Token Model',True,True);note('比较先求和与后求和。')
    select(3,'RAG-Token','Finally, we note',True,True);note('逐词边缘化。')
    # Keep one saved note with the previous geometry-only schema; reopen from disk.
    p.evaluate("""async()=>{const db=await new Promise(r=>{const q=indexedDB.open('academic-reader-notes');q.onsuccess=()=>r(q.result)});const tx=db.transaction('notes','readwrite');const q=tx.objectStore('notes').openCursor();q.onsuccess=()=>{if(q.result){const a=q.result.value;delete a[0].selectionKey;q.result.update(a)}};await new Promise(r=>tx.oncomplete=r);db.close()}""")
    p.reload();p.locator('#open-pdf-input').set_input_files(PDF)
    text,count=paste('formulas')
    assert count==2 and '译文' not in text and not calls and '页公式' not in text and text.count('∑')==3 and text.count('∏')==2,text
    select(1,'Retrieval-Augmented Generation for','Knowledge-Intensive NLP Tasks');note('论文标题')
    select(4,'At test time', 'RAG-Token',False,True);note('比较解码目标。')
    select(4,'The RAG-Token model can be seen','into a standard beam decoder.');note('结合束搜索解码。')
    setting(p,False);off,_=paste('off');assert not calls
    setting(p,True);on,_=paste('on')
    assert len(calls)==3 and on.count('**译文')==3,on
    assert 'MATH1' not in on
    for attempt in range(3):
        select(1,'Retrieval-Augmented Generation for')
        try:
            p.get_by_role('button',name='翻译',exact=True).click(timeout=2000)
            break
        except PlaywrightTimeout:
            if attempt==2: raise
    d=p.get_by_role('dialog',name='翻译结果')
    expect(d.locator('button[aria-label="复制译文"]')).to_be_enabled(timeout=90000)
    box=d.bounding_box();hdr=d.locator('[data-drag-page]');h=hdr.bounding_box()
    # Midpoint of the actual empty space after the last visible status glyph.
    right=hdr.locator('span').last.evaluate("e=>{let r=new Range();r.selectNodeContents(e);return r.getBoundingClientRect().right}")
    x=(right+h['x']+h['width'])/2;y=h['y']+h['height']/2
    assert right<x<h['x']+h['width']
    dx=-65 if box['x']>100 else 65
    p.mouse.move(x,y);p.mouse.down();p.mouse.move(x+dx,y+25,steps=8);p.mouse.up()
    assert abs(d.bounding_box()['x']-box['x']-dx)<3
    # Select actual body glyphs with the mouse and copy through the OS.
    body=d.locator('.whitespace-pre-wrap').first
    rect=body.evaluate("""e=>{let r=new Range();r.selectNodeContents(e);const b=r.getClientRects()[0];return [b.left,b.right,b.top+b.height/2]}""")
    p.mouse.move(rect[0],rect[2]);p.mouse.down();p.mouse.move(rect[1],rect[2],steps=12);p.mouse.up()
    selected=p.evaluate("getSelection().toString()");assert selected.strip()
    p.keyboard.press('Control+c')
    p.evaluate("()=>{const t=document.createElement('textarea');t.id='body-paste';document.body.append(t);t.focus()}")
    scratch=p.locator('#body-paste');scratch.press('Control+v');assert scratch.input_value()==selected
    scratch.evaluate('e=>e.remove()')
    for name in ['增大字号','减小字号','复制译文','重新翻译','关闭']:
        d.locator(f'button[aria-label="{name}"]').click()
    # Deliberately omit one marker and duplicate another, after clearing only
    # the isolated test profile's excerpt cache.
    p.evaluate("""async()=>{const db=await new Promise(r=>{const q=indexedDB.open('academic-reader-excerpt-translations');q.onsuccess=()=>r(q.result)});const tx=db.transaction('translations','readwrite');tx.objectStore('translations').clear();await new Promise(r=>tx.oncomplete=r);db.close()}""")
    p.evaluate("""() => {
      const fetch0=window.fetch.bind(window);
      window.fetch=(url,init)=>{
        if(String(url).includes('/api/translate') && init?.body) {
          const text=JSON.parse(init.body).text;
          if(text.includes('MATH1')) return Promise.resolve(Response.json({
            translation:text.includes('MATH2')?'示例 MATH1 MATH1':'缺少公式的译文',engine:'local'
          }));
        }
        return fetch0(url,init);
      };
    }""")
    p.get_by_role('button',name='复制阅读摘录',exact=True).click()
    expect(p.get_by_text('已复制 5 条阅读摘录。2 条未能补译，已保留原文和笔记。',exact=True).last).to_be_visible(timeout=60000)
    print(kind,'PASS drag from blank header and controls',flush=True)

if __name__=='__main__':
    import sys
    with sync_playwright() as pw:
        if 'desktop' not in sys.argv:
            b=pw.chromium.launch(executable_path=CHROME);p=b.new_page(viewport={'width':1400,'height':900})
            p.goto('http://127.0.0.1:18746');exercise(p,'web');b.close()
        if 'web' not in sys.argv:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,open_reader(pw,Path(tmp)) as p:exercise(p,'desktop')
