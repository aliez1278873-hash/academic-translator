"""Click-to-paste acceptance on an isolated Chrome/Electron profile with the actual paper."""
import argparse
import mimetypes
from urllib.parse import unquote, urlsplit
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from verify_desktop_redesign import CHROME, nav
from verify_packaged_reading import open_reader

ROOT = Path(__file__).resolve().parents[1]
PAPER = Path.home() / 'Desktop/文献阅读/Attention_Is_All_You_Need.pdf'
OUT = ROOT / 'verify/optimization/formula-export'
TRACE = """() => {
  window.logs=[];
  const log=(stage,extra={})=>logs.push({stage,t:Math.round(performance.now()),active:navigator.userActivation.isActive,...extra});
  let fetch0=window.fetch;
  window.fetch=async (...args)=>{
    let url=args[0]?.url??String(args[0]);
    if(!url.includes('/api/translate'))return fetch0(...args);
    log('translate',{body:JSON.parse(args[1].body).text});
    // Force the isolated backend to run the model on a frontend cache miss.
    args[1]={...args[1],body:JSON.stringify({...JSON.parse(args[1].body),bypass_cache:true})};
    let r=await fetch0(...args);
    await new Promise(done=>setTimeout(done,5800)); log('translated',{status:r.status}); return r;
  };
  for(const m of ['writeText','write']){
    if(!navigator.clipboard?.[m]) continue;
    const f=navigator.clipboard[m].bind(navigator.clipboard);
    navigator.clipboard[m]=async v=>{
      log(m,typeof v==='string'?{markdown:v}:{});
      if(m==='write')v[0].getType('text/plain').then(b=>b.text()).then(
        markdown=>log('Markdown ready',{markdown}),()=>{});
      try {if(window.denyWrite)throw new DOMException('test refusal','NotAllowedError');
        await f(v);log(m+' OK');
      }catch(e){log(m+' rejected',{error:e.message});throw e;}
    };
  }
  const exec=document.execCommand.bind(document);
  document.execCommand=(c,...a)=>{const ok=c==='copy'&&window.denyWrite?false:exec(c,...a);log(c,{ok});return ok};
}"""

def select(page, n, start, end=None):
    page.locator(f'[data-page-number="{n}"]').evaluate(
        "el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_timeout(400)
    layer = page.locator(f'[data-page-number="{n}"] .textLayer')
    start_el=layer.get_by_text(start,exact=True).first
    # The reader replaces the text layer on zoom/nav; resolve the live span
    # for each action instead of retaining a detached element during scrolling.
    start_el.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})",timeout=30000)
    page.wait_for_timeout(220)
    quote=start_el.evaluate("""(el,end)=>{
        const spans=[...el.closest('.textLayer').querySelectorAll('span')];
        const e=end?spans.slice(spans.indexOf(el)).find(s=>s.textContent===end):el;
        const r=new Range();r.setStart(el.firstChild,0);r.setEnd(e.firstChild,e.firstChild.length);
        getSelection().removeAllRanges();getSelection().addRange(r);
        el.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}));return r.toString();
    }""",end)
    expect(page.get_by_role('toolbar',name='选区操作')).to_be_visible()
    return quote

def retain(page,n,start,end=None,note=None):
    raw=select(page,n,start,end)
    if note:
        page.get_by_role('button',name='笔记',exact=True).click()
        page.get_by_label('笔记内容').fill(note)
        page.get_by_role('button',name='保存笔记').click()
    else:
        page.get_by_role('button',name='薄荷绿标记').click()
    return raw

def export(page, expire=False):
    page.evaluate('window.logs=[]')
    btn=page.get_by_role('button',name='复制阅读摘录',exact=True)
    btn.click()
    if expire: page.wait_for_timeout(6800)  # No automation polls during the gesture expiry window.
    expect(btn).to_be_enabled(timeout=100000)
    trace=page.evaluate('logs')
    nav(page,'文本翻译').click()
    editor=page.locator('textarea[data-manual-input]')
    editor.fill('');editor.press('Control+v')
    pasted=editor.input_value()
    nav(page,'阅读').click()
    return trace,pasted

def setting(page,on):
    page.get_by_role('button',name='设置',exact=True).first.click()
    d=page.get_by_role('dialog',name='设置')
    d.get_by_role('checkbox',name='导出阅读摘录时附上译文',exact=False).set_checked(on)
    d.get_by_role('button',name='完成',exact=True).click()

def run(page,kind,baseline):
    page.locator('#open-pdf-input').set_input_files(PAPER)
    expect(page.locator('.textLayer span').first).to_be_visible(timeout=60000)
    # A known unrelated clipboard value distinguishes a stale paste after denial.
    page.evaluate("() => {const t=document.createElement('textarea');t.id='sentinel';t.value='QA clipboard sentinel';document.body.append(t);t.select()}")
    page.keyboard.press('Control+c')
    page.locator('#sentinel').evaluate('el=>el.remove()')
    page.evaluate(TRACE)
    phrase='Another way of describing this is as two convolutions with kernel size 1.'
    retain(page,5,phrase)
    cold = None
    for mode in ['cold','warm','off']:
        if mode=='off':setting(page,False)
        trace,md=export(page,expire=mode=='cold')
        print(kind,mode,[(e['stage'],e['t']-trace[0]['t'],e['active'],e.get('ok',''),e.get('error','')) for e in trace], 'pasted:', phrase in md,flush=True)
        if not baseline:
            assert phrase in md and ('**译文' in md)==(mode!='off'),md
            assert sum(e['stage']=='translate' for e in trace)==(mode=='cold')
            if mode=='cold':
                cold=md
                assert md.partition('**译文**')[2].strip()
                assert [e['markdown'] for e in trace if e['stage']=='Markdown ready']==[md]
            if mode=='warm': assert md==cold
    a=retain(page,4,'Attention(','(1)','核对分母和转置。')
    retain(page,5,'FFN(','(2)')
    b=retain(page,5,'FFN(','(2)','两层使用不同的权重。')
    saved=page.evaluate('''async () => {
        const db=await new Promise(resolve=>{const req=indexedDB.open('academic-reader-notes');req.onsuccess=()=>resolve(req.result)});
        const req=db.transaction('notes').objectStore('notes').getAll();
        const rows=await new Promise(resolve=>req.onsuccess=()=>resolve(req.result.flat()));
        db.close();return rows.map(n=>[n.selectionKey,n.excerpt]);
    }''')
    print(kind,'saved',saved,flush=True)
    trace,md=export(page)
    print(kind,'selection',repr(a),repr(b),'markdown',repr(md),flush=True)
    if not baseline:
        assert md.count('FFN(')==1 and md.count('Attention(')==1
        assert ' / ' in md and 'sqrt(d_k)' in md and '^T' in md and md.count('_1')==2,md
        OUT.mkdir(exist_ok=True,parents=True)
        (OUT/(kind+'.md')).write_text(md,encoding='utf8')
        setting(page,True)
        retain(page,5,'The dimensionality of input and output is','= 512','含正文和数学的选段。')
        trace,md=export(page)
        requests=[e['body'] for e in trace if e['stage']=='translate']
        assert requests==['The dimensionality of input and output is MATH1'],requests
        assert md.count('d_model = 512')==2,md
        (OUT/(kind+'-mixed.md')).write_text(md,encoding='utf8')
        page.evaluate('window.denyWrite=true;window.logs=[]')
        page.get_by_role('button',name='复制阅读摘录',exact=True).click()
        manual=page.get_by_label('待复制的 Markdown')
        expect(manual).to_have_value(md,timeout=30000)
        manual.focus();manual.press('Control+a');manual.press('Control+c')
        page.evaluate("() => {const t=document.createElement('textarea');t.id='manual-paste';document.body.append(t);t.focus()}")
        scratch=page.locator('#manual-paste');scratch.press('Control+v')
        assert scratch.input_value()==md
        scratch.evaluate('el=>el.remove()')
        page.evaluate('window.denyWrite=false')
        page.get_by_role('button',name='重试复制').click()
        expect(manual).to_have_count(0)
        nav(page,'文本翻译').click()
        ed=page.locator('textarea[data-manual-input]');ed.fill('');ed.press('Control+v')
        assert ed.input_value()==md
        assert not [e for e in page.evaluate('logs') if e['stage']=='translate']
        print(kind,'PASS formula, mixed prose, refusal and retry',flush=True)
        nav(page,'阅读').click()
        # Old-format note in the isolated profile: no character offsets.
        page.evaluate('''async () => {
          const db=await new Promise(res=>{const q=indexedDB.open('academic-reader-notes');q.onsuccess=()=>res(q.result)});
          const tx=db.transaction('notes','readwrite'),q=tx.objectStore('notes').openCursor();
          q.onsuccess=()=>{const c=q.result;if(c){c.update(c.value.map(n=>{
            if(n.page===4)delete n.selectionKey;return n;
          }));c.continue()}};
          await new Promise((res,rej)=>{tx.oncomplete=res;tx.onerror=rej});db.close();
        }''')
        trace,legacy=export(page)
        assert 'QK^T' in legacy and 'sqrt(d_k)' in legacy and '核对分母和转置。' in legacy
        assert 'QKT' not in legacy and not [e for e in trace if e['stage']=='translate'],(legacy,trace)
        print(kind,'PASS unanchored formula retains note and page',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--baseline',action='store_true')
    parser.add_argument('--target',choices=['web','desktop','both'],default='both')
    parser.add_argument('--baseline-static',type=Path)
    parser.add_argument('--pdf',type=Path,default=PAPER)
    parser.add_argument('--url',default='http://127.0.0.1:18746')
    opts=parser.parse_args();PAPER=opts.pdf
    with sync_playwright() as pw:
        if opts.target!='desktop':
            browser=pw.chromium.launch(executable_path=CHROME)
            page=browser.new_page(viewport={'width':1400,'height':900})
            if opts.baseline_static and opts.baseline:
                root=opts.baseline_static.resolve()
                def static(route):
                    name=unquote(urlsplit(route.request.url).path).lstrip('/') or 'index.html'
                    file=(root/name).resolve()
                    if file.is_relative_to(root) and file.is_file():
                        mime='application/javascript' if file.suffix in ['.mjs','.js'] else mimetypes.guess_type(name)[0]
                        route.fulfill(path=file,content_type=mime or 'application/octet-stream')
                    else:route.continue_()
                page.route(opts.url.rstrip('/')+'/**',static)
            page.goto(opts.url)
            run(page,'web',opts.baseline);browser.close()
        if opts.target!='web':
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, open_reader(pw,Path(folder)) as page:
                run(page,'desktop',opts.baseline)

