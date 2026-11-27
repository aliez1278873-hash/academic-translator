"""Real PDF selection, old note replay, clipboard/Notepad/HTML paste acceptance."""
import argparse, ctypes, json, os, subprocess, tempfile, time
from pathlib import Path
import win32clipboard, win32gui, win32process
from playwright.sync_api import expect, sync_playwright, TimeoutError as PlaywrightTimeout
from verify_packaged_reading import open_reader
from verify_desktop_redesign import CHROME
from verify_formula_export import setting

ROOT=Path(__file__).resolve().parents[1]
PDF=Path.home()/'Desktop/文献阅读/2005.14165v4.pdf'
OUT=ROOT/'verify/optimization/gpt3-excerpts'
FIXTURE=OUT/'existing-note.json'
OUT.mkdir(exist_ok=True,parents=True)
def notepad_paste():
    # Target only the new test process; never select an existing user's editor.
    with tempfile.TemporaryDirectory() as tmp:
        file=Path(tmp)/(Path(tmp).name+'-excerpt.txt');file.touch()
        proc=subprocess.Popen(['notepad.exe',str(file)])
        try:
            for _ in range(80):
                windows=[]
                win32gui.EnumWindows(lambda h,_: windows.append(h) if file.name in win32gui.GetWindowText(h) and win32gui.GetClassName(h)=='Notepad' else None,None)
                edits=[]
                if windows:win32gui.EnumChildWindows(windows[0],lambda h,_:edits.append(h) if win32gui.GetClassName(h) in ('Edit','RichEditD2DPT') else None,None)
                ed=edits[0] if edits else 0
                if ed:break
                time.sleep(.1)
            assert ed,'Isolated Notepad edit control unavailable'
            win32gui.SendMessage(ed,0x302,0,0)
            length=win32gui.SendMessage(ed,14,0,0)
            buf=ctypes.create_unicode_buffer(length+1)
            ctypes.windll.user32.SendMessageW(ed,13,len(buf),ctypes.byref(buf))
            result=buf.value.replace('\r\n','\n').replace('\r','\n')
            win32gui.SendMessage(ed,12,0,'')
            return result
        finally:
            if proc.poll() is None and windows and win32process.GetWindowThreadProcessId(windows[0])[1]==proc.pid:
                if win32gui.GetClassName(ed)=='Edit':win32gui.PostMessage(windows[0],0x10,0,0)

def run(p,kind,baseline):
    name='before' if baseline else kind
    p.locator('#open-pdf-input').set_input_files(PDF)
    expect(p.locator('.textLayer span').first).to_be_visible(timeout=60000)
    calls=[]
    p.on('request',lambda r:calls.append(r.post_data_json['text']) if r.method=='POST' and '/api/translate' in r.url else None)
    raw={}
    def select(n,start,end,note,after='',startoffset=0,endoffset=None):
        page=p.locator(f'[data-page-number="{n}"]')
        page.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})");p.wait_for_timeout(450)
        page.locator('.textLayer span').first.wait_for(timeout=30000)
        page.evaluate("""(e,[start,end,after])=>{
          const ss=[...e.querySelectorAll('.textLayer span')];let min=after?ss.findIndex(s=>s.textContent.includes(after))+1:0;
          const i=ss.findIndex((s,k)=>k>=min&&s.textContent.includes(start));
          const j=ss.findIndex((s,k)=>k>=i&&s.textContent.includes(end));
          if(i<0||j<0)throw Error('missing '+[start,end]);window.bounds=[ss[i],ss[j]];
          ss[i].scrollIntoView({block:'center',behavior:'instant'});
        }""",[start,end,after])
        p.wait_for_timeout(250)
        raw[note]=p.evaluate("""([start,end,offset,last])=>{let [a,b]=bounds,r=new Range();
          r.setStart(a.firstChild,a.textContent.indexOf(start)+offset);r.setEnd(b.firstChild,b.textContent.indexOf(end)+(last??end.length));
          getSelection().removeAllRanges();getSelection().addRange(r);a.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}));
          return {dom:r.toString(),selection:getSelection().toString()}}""",[start,end,startoffset,endoffset])
        p.get_by_role('button',name='笔记',exact=True).evaluate('e=>e.click()',timeout=8000)
        p.get_by_label('笔记内容').fill(note);p.get_by_role('button',name='保存笔记').click()
        expect(p.get_by_role('dialog',name='选段笔记')).to_have_count(0)
    asyncdb="""async (seed)=>{const db=await new Promise(res=>{let q=indexedDB.open('academic-reader-notes');q.onsuccess=()=>res(q.result)});
      const tx=db.transaction('notes',seed?'readwrite':'readonly'),store=tx.objectStore('notes');
      if(seed)store.put(seed.notes,seed.id);
      const req=store.openCursor();let result;req.onsuccess=()=>{if(req.result)result={id:req.result.key,notes:req.result.value}};
      await new Promise(res=>tx.oncomplete=res);db.close();return result}"""
    if baseline:
        select(8,'Here','attention head.','模型参数')
        FIXTURE.write_text(json.dumps(p.evaluate(asyncdb,None),ensure_ascii=False),encoding='utf8')
    else:
        p.evaluate(asyncdb,json.loads(FIXTURE.read_text(encoding='utf8')))
    select(10,'P','answer context)','完整分式',after='by computing')
    select(10,'P','context)','仅分子',after='by computing')
    select(3,'[VSP','17]','引用')
    select(1,'Recent work has','and of GPT-3 in general.','摘要')
    select(1,'∗','Johns Hopkins University, OpenAI','脚注',after='and of GPT-3 in general.')
    saved=p.evaluate(asyncdb,None)
    for label in ['摘要','脚注','完整分式','仅分子']:
        excerpt=next(n['excerpt'] for n in saved['notes'] if n['text']==label)
        if label=='摘要': assert excerpt.endswith('and of GPT-3 in general.') and 'Equal contribution' not in excerpt
    setting(p,False)
    def paste(label):
        button=p.get_by_role('button',name='复制阅读摘录',exact=True);button.click()
        expect(button).to_be_enabled(timeout=120000)
        expect(p.get_by_text('已复制',exact=False).last).to_be_visible(timeout=30000)
        win32clipboard.OpenClipboard()
        try:
            html=win32clipboard.GetClipboardData(win32clipboard.RegisterClipboardFormat('HTML Format'))
            raw[label+'HtmlSpaceEntity']=b'&#x20;' in html
            clip=win32clipboard.GetClipboardData(13).replace('\r\n','\n')
        finally:win32clipboard.CloseClipboard()
        assert clip.startswith('# 2005.14165v4.pdf'), 'Expected native clipboard to contain the current PDF'
        txt=notepad_paste()
        raw[label+'Clipboard']=clip
        assert txt==clip, 'Notepad paste differs from native Unicode clipboard'
        (OUT/(name+'-'+label+'.txt')).write_text(txt,encoding='utf8')
        p.bring_to_front()
        p.evaluate("""()=>{const a=document.createElement('article');a.id='richQA';a.contentEditable='true';a.style='position:fixed;inset:0;background:white;color:black;overflow:auto;padding:30px;z-index:99999;font:16px Arial';document.body.append(a)}""")
        rich=p.locator('#richQA');rich.press('Control+v')
        assert rich.locator('img').evaluate_all("a=>a.every(i=>i.complete&&i.naturalWidth)")
        for n in [8,10]:
            h=rich.get_by_text(f'第 {n} 页',exact=True)
            h.evaluate("el=>el.scrollIntoView({block:'start'})")
            # Crop the screenshot of the pasted editor, not a reconstruction.
            rect=h.evaluate("""el=>{let b=el.getBoundingClientRect(),end=el.nextElementSibling;
                while(end?.nextElementSibling && end.nextElementSibling.tagName!=='H2') end=end.nextElementSibling;
                return {x:b.x,y:b.y,width:b.width,height:end.getBoundingClientRect().bottom-b.y}}""")
            p.screenshot(path=str(OUT/(name+'-'+label+f'-p{n}.png')),clip=rect)
        raw[label]={'alt':rich.locator('img').evaluate_all('imgs=>imgs.map(i=>i.alt)'), 'richText':rich.inner_text()}
        rich.evaluate('a=>a.remove()');return txt
    off=paste('off')
    if not baseline:
        assert 'n_params is the total number' in off and 'd_ff = 4 * d_model' in off,off[-1600:]
        assert 'P(completion | context) / P(completion | answer context)' in off and '[VSP+17]' in off
        assert '∗ Equal contribution' in off and '† Johns Hopkins University, OpenAI' in off
        assert '距页顶' not in off and '&#x20;' not in off
        assert not raw['offHtmlSpaceEntity'] and not calls
        assert raw['off']['alt'].count('P(completion | context)')==1
        setting(p,True);on=paste('on')
        assert 'MATH1' not in on and 'n_params' in on.split('Here n_params')[1].split('模型参数')[0].split('**译文**')[1]
    raw['saved']=[(n['text'],n['excerpt']) for n in saved['notes']]
    raw['requests']=calls
    (OUT/(name+'-trace.json')).write_text(json.dumps(raw,ensure_ascii=False,indent=2),encoding='utf8')
    print(name,'PASS',len(calls),'translation requests',flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('target',choices=['before','web','desktop']);opt=ap.parse_args()
    with sync_playwright() as pw:
        if opt.target=='desktop':
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t,open_reader(pw,Path(t)) as p:run(p,'desktop',False)
        else:
            b=pw.chromium.launch(executable_path=CHROME,headless=False);p=b.new_page(viewport={'width':1250,'height':800});p.goto('http://127.0.0.1:18746');run(p,'web',opt.target=='before');b.close()
