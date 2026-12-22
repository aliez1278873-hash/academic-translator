"""Exercise unpacked Electron builds with disposable storage and local response fixtures."""
import argparse, json, sys, tempfile, hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import r2_desktop as ui
import r2_layout as layout
import r2_legacy as legacy
from pypdf import PdfReader


def install(q, fixed):
    ui.replay(q,[('caption','R',0,k,v) for k,v in layout.CAPTIONS.items()])
    q.evaluate(r"""async fixed=>{
        const orig=fetch, meta=await (await orig('/api/status')).json()
        window.calls=[]
        window.fetch=(u,i)=>{
            if(!String(u).endsWith('/translate/layout-block'))return orig(u,i)
            const {text,engine}=JSON.parse(i.body), entry=fixed[text]
            calls.push([text,entry?.[1]||'R2 fixture / synthetic'])
            if(!entry)return orig(u,i)
            rows.push([performance.now(),text.slice(0,32),entry[1]])
            const parts=entry[0].split(/(\[\[F\d+\]\])/).filter(Boolean).map(s=>s.startsWith('[[F')?+s.slice(3,-2):s)
            const local=engine==='local'
            return Promise.resolve(new Response(JSON.stringify({parts,engine,cached:false,
              model:local?meta.local_model:meta.model,prompt_version:meta.prompt_version,
              translation_profile:local?meta.local_profile:meta.translation_profile}),{headers:{'Content-Type':'application/json'}}))
        }
    }""",fixed)


def jump(q,n):
    q.get_by_label("跳转到页码").fill(str(n))
    ui.center(q,n)
    if not q.get_by_role('button',name='退出对照',exact=True).count():
        q.get_by_role('button',name='正文翻译',exact=True).click()
    q.wait_for_timeout(760)
    ui.center(q,n)
    sheet=q.locator(f'.pdf-page[data-page-number="{n}"]').locator('..').locator('.translation-paper')
    sheet.wait_for(state='attached')
    q.wait_for_function("s=>s.dataset.inkReady==='true'&&!s.querySelector('.segment-pending')",arg=sheet.element_handle())
    q.evaluate("()=>document.fonts.ready.then(()=>true)")
    q.wait_for_timeout(400)
    return sheet


def monitor(q,out,a,doc,n,ms):
    if doc=='X':
        targets={1:['p1b0'],5:['p5b0'],7:['p7b22','p7b23']}.get(n,[])
        cases=[(k,k,'') for k in targets]
    else:
        cases=[]
        for tag,book,page,prefix,translation in ui.CASES:
            if (book,page)!=(doc,n):continue
            item,=[s for s in a['segments'] if s['block']['text'].startswith(prefix)]
            cases.append((tag+('-a' if prefix=='Provided proper' else ''),item['block']['id'],
                          translation.replace('[[F0]]','').split(' ')[0]))
    for label,k,word in cases:
        ui.focus(q,k)
        q.wait_for_function("()=>!document.querySelector('.segment-pending')&&(!rows.length||performance.now()-rows.at(-1)[0]>600)")
        r=q.evaluate(ui.WATCH,dict(id=k,ms=ms))
        r['ok']=bool(r['duration']>=ms and r['text'] and word in r['text'] and not r['extra'] and r['ro']==1
                     and len(r['events'])==1 and all(e['connected'] and e['visible'] and not e['button']
                     and not e['overflow'] and e['written']==e['computed'] for e in r['events']))
        ui.save(out/(label+'-watch.json'),r)
        print(label,r['ok'],r['frame'],r['toggles'],r['fonts'],r['heights'],flush=True)
        ui.capture(q,out/(label+'-end.png'))


def run(args):
    out=args.out.resolve()
    out.mkdir(exist_ok=False)
    ui.DOCS['X']=args.pdf.name
    ui.BOOKS=args.pdf.parent
    exe=next((args.build/'win-unpacked').glob('*.exe')).resolve()
    assert (exe.parent/'resources/backend/frontend/index.html').is_file()
    fixed=json.loads(args.fixed.read_text('utf8'))
    doc=args.doc
    pages=args.pages or list(range(1,len(PdfReader(ui.BOOKS/ui.DOCS[doc]).pages)+1))
    with tempfile.TemporaryDirectory(prefix='r3-p1-') as temp, ui.sync_playwright() as pw, ui.open_reader(
            pw,Path(temp),'--disable-backgrounding-occluded-windows','--disable-renderer-backgrounding',
            '--disable-background-timer-throttling',exe=exe) as q:
        q.wait_for_timeout(600)
        q.on('pageerror',lambda e:print(str(e)[:160],flush=True))
        q.on('dialog',lambda d:d.dismiss())
        q.set_default_timeout(15000)
        q.emulate_media(reduced_motion='no-preference')
        install(q,fixed if doc=='X' else {})
        ui.load(q,doc)
        ui.save(out/'env.json',dict(exe=str(exe),pdf=ui.DOCS[doc],pages=pages,
                browser=q.evaluate("()=>[navigator.userAgent,innerWidth,innerHeight,devicePixelRatio]"),
                mode='intercepted',hash=hashlib.sha256(exe.read_bytes()).hexdigest()))
        for n in pages:
            sheet=jump(q,n)
            a=legacy.snapshot(q,n,sheet)
            ui.save(out/f'p{n}.json',a)
            ui.save(out/'calls.json',q.evaluate('calls'))
            print(doc,n,len(a['segments']),len(a['issues']),len(a['overflow']),flush=True)
            if doc=='X' and n in [1,5,7]:
                for k in {1:['p1b0'],5:['p5b0'],7:['p7b22','p7b23']}[n]:
                    if not q.locator(f'[data-block="{k}"]').count():continue
                    ui.focus(q,k)
                    ui.capture(q,out/f'{k}.png')
            else:ui.capture(q,out/f'p{n}.png')
            if args.ms:monitor(q,out,a,doc,n,args.ms)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ['pdf','build','fixed','out']:p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--doc',choices='XAR',default='X')
    p.add_argument('--pages',type=int,nargs='+')
    p.add_argument('--ms',type=int,default=0)
    run(p.parse_args())
