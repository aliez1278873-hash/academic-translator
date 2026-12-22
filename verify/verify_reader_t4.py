"""T4 packaged-reader observations. Run from repo root with a private profile."""
import argparse
import ctypes
import hashlib
import json
import tempfile
import io
import base64
from PIL import Image
from pathlib import Path

from playwright.sync_api import sync_playwright
from attention_desktop_baseline import save
from verify_packaged_reading import open_reader
from verify_parallel_reader import center_original
from verify_display_math_desktop import CASES
from verify_parallel_page import CHINESE, GOLD

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / 'run-tmp'
PDF = Path.home() / 'Desktop/文献阅读/Attention_Is_All_You_Need.pdf'
TITLE = '4 Why Self-Attention'
SHORT = '4 为什么要在模型中使用自注意力机制'
LONG = SHORT + '：在不同序列长度下比较各层的计算开销与依赖路径' * 10
GROUPS = [
    (6,'09',[TITLE]), (5,'05-06',[]),
    (1,'02',['Equal contribution.', 'Work performed while at Google Brain','Work performed while at Google Research']),
    (8,'11',['Table 2: The Transformer']), (8,'13',['We used values of']),
    (9,'14',['We trained a 4-layer']), (13,'16',['Figure 3:']),
    (1,'01',['Provided proper attribution','Attention Is All You Need']),
    (4,'03',['We call our particular']), (7,'10',['This corresponds to increasing']),
    (13,'15',['Attention Visualizations']), (3,'control',['3.1 Encoder']),
    (4,'04',['To illustrate why']),
]

def archive():
    results = {}
    for f in [TMP/'attention-T0-live/desktop/translations.jsonl', TMP/'attention-T1/desktop/translations.jsonl',
              TMP/'attention-T2/accepted/attention/translations.jsonl',TMP/'attention-T3/accepted/api/responses.json']:
        rows = json.loads(f.read_text('utf8')) if f.suffix=='.json' else map(json.loads,f.read_text('utf8').splitlines())
        for r in rows:
            v=r.get('output') or {}
            if r['status']==200 and v.get('engine')=='api' and not v.get('fallback_reason'):
                q=r['input']
                key=json.dumps([q.get(k,'') for k in ('text','context_before','context_after')],separators=(',',':'),ensure_ascii=False)
                results[key]=[v,str(f.relative_to(ROOT))]
    fresh=TMP/'attention-T4/fresh-api.json'
    if fresh.exists():results.update(json.loads(fresh.read_text('utf8')))
    return results

def capture(args):
    out=TMP/'attention-T4'/args.out
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sync_playwright() as pw:
        p=Path(tmp)
        save(p/'window-state.json',{'maximized':True})
        with open_reader(pw,p,exe=args.exe.resolve(),configured_api=args.fill) as page:
            page.get_by_role('button',name='设置',exact=True).first.click()
            page.get_by_role('radio',name='DeepSeek API',exact=False).check()
            page.get_by_role('button',name='关闭设置').click()
            page.evaluate("""([db,override,title,fill,grad,variants])=>{
              const original=window.fetch.bind(window);window.qaRequests=[];
              window.fetch=async(url,init)=>{
                if(!String(url).endsWith('/translate/layout-block'))return original(url,init);
                const q=JSON.parse(init.body);
                let [value,source]=db[JSON.stringify([q.text,q.context_before||'',q.context_after||''])] || [];
                if(!value && fill){
                  const res=await original(url,init), data=await res.clone().json();
                  if(res.ok && data.engine==='api'){value=data;source='T4 live API';}
                  else {window.qaRequests.push({q,value:data,source:'upstream error'});return res;}
                }
                if(!value || q.text.startsWith('To illustrate why') && override==='footnote'){
                  source='identity fixture';value={parts:q.text.split(/(\\[\\[F\\d+\\]\\])/g).filter(Boolean).map(s=>s.startsWith('[[F')?+s.slice(3,-2):s)};
                }
                if(q.text===title && override && override!=='footnote'){source='paired title fixture';value={parts:[override]};}
                if(grad){
                    const sample=variants.find(([prefix])=>q.text.startsWith(prefix));
                    if(sample){
                        const ids=Array.from(q.text.matchAll(/\\[\\[F(\\d+)\\]\\]/g),m=>Number(m[1]));
                        const parts=sample[1].split(/(§)/).map(s=>s==='§'?ids.shift():s).filter(s=>s!==undefined);
                        if(grad==='long' && q.text.startsWith('As shown'))parts.push('为了清楚说明各个梯度在这一计算过程中的作用，读者可以结合图中的特征图逐一对照。'.repeat(18));
                        value={parts:[...parts,...ids]};source='Grad-CAM existing Chinese layout fixture';
                    }
                }
                window.qaRequests.push({q,value,source,t:performance.now()});
                return Promise.resolve(new Response(JSON.stringify(value),{headers:{'Content-Type':'application/json'}}));
              };
            }""",[archive(),{'short':SHORT,'long':LONG,'footnote':'footnote'}.get(args.variant),TITLE,args.fill,
                   args.grad,[[entry[1],text] for entry,text in zip(GOLD,CHINESE)]])
            page.evaluate(Path(__file__).with_name('attention_trace.js').read_text('utf8'))
            page.locator('#open-pdf-input').set_input_files(TMP/'grad-cam-v4.pdf' if args.grad else PDF)
            env=page.evaluate("()=>({window:[outerWidth,outerHeight],viewport:[innerWidth,innerHeight],work:[screen.availWidth,screen.availHeight],dpr:devicePixelRatio,bundle:document.querySelector('script[type=module]').src})")
            ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            env.update(systemDpi=ctypes.windll.user32.GetDpiForSystem(),exe=str(args.exe),profile='temporary',engine='DeepSeek API selected, offline replay')
            save(out/'environment.json',env)
            page.bring_to_front()
            cdp=page.context.new_cdp_session(page)
            latest=[]
            film=[]
            recording=False
            def frame(event):
                cdp.send('Page.screencastFrameAck',{'sessionId':event['sessionId']})
                latest.append(event['data'])
                if recording:
                    film.append((event['metadata']['timestamp'],event['data']))
            cdp.on('Page.screencastFrame',frame)
            def snapshot(clip):
                latest.clear()
                cdp.send('Page.startScreencast',{'format':'png','maxWidth':3000,'maxHeight':2200})
                for _ in range(12):
                    page.wait_for_timeout(80)
                    if latest:break
                cdp.send('Page.stopScreencast')
                if not latest:return None
                im=Image.open(io.BytesIO(base64.b64decode(latest[-1])))
                sx,sy=im.width/env['viewport'][0],im.height/env['viewport'][1]
                x,y,w,h=[clip[k] for k in ('x','y','width','height')]
                crop=im.crop((round(x*sx),round(y*sy),round((x+w)*sx),round((y+h)*sy)))
                data=io.BytesIO()
                crop.save(data,format='PNG')
                return data.getvalue()
            def capture_element(loc,path):
                clip=loc.evaluate("""e=>{const r=e.getBoundingClientRect(),v=e.closest('[data-reader-scroll]').getBoundingClientRect();
                    const x=Math.max(r.left,v.left,0),y=Math.max(r.top,v.top,0);
                    return {x,y,width:Math.min(innerWidth,r.right,v.right)-x,height:Math.min(innerHeight,r.bottom,v.bottom)-y}
                }""")
                for _ in range(4):
                    data=snapshot(clip)
                    if data:
                        path.write_bytes(data)
                        return
                raise RuntimeError('No composited frame for '+str(path))
            groups=[(4,'grad',['As shown'])] if args.grad else GROUPS
            for n,tag,prefixes in groups:
                if args.only and tag not in args.only:continue
                center_original(page,n)
                page.get_by_role('button',name='正文翻译',exact=True).click()
                paper=page.locator(f'.pdf-page[data-page-number="{n}"]').locator('..').locator('.translation-paper')
                paper.wait_for(timeout=90000)

                def ready():
                    page.wait_for_function("""n=>{const p=document.querySelector('.pdf-page[data-page-number="'+n+'"]')?.parentElement.querySelector('.translation-paper');return p?.dataset.inkReady==='true' && p.querySelector('dialog') && !p.querySelector('.segment-pending')}""",arg=n,timeout=90000)
                    page.evaluate('()=>document.fonts.ready.then(()=>true)')
                ready()
                snap=page.evaluate('n=>attentionBaseline.snapshot(n)',n)
                ids=[next(s['block']['id'] for s in snap['segments'] if s['block']['text'].startswith(a)) for a in prefixes]
                eq=[rect for _,rect,_ in CASES['attention'].get(n,[])] if tag in ('05-06','09','03','10') else []
                def position():
                    return paper.evaluate("""(p,[ids,eq,notice])=>{
                      const z=parseFloat(p.querySelector('.paper-typeset').style.transform.slice(6)), base=p.getBoundingClientRect();
                      const boxes=ids.map(id=>p.querySelector('[data-block="'+id+'"]').getBoundingClientRect());
                      for(const [x,y,r,b] of eq)boxes.push({top:base.top+y*z,bottom:base.top+b*z,left:base.left+x*z,right:base.left+r*z});
                      if(notice && p.querySelector('.paper-notice')) boxes.push(p.querySelector('.paper-notice').getBoundingClientRect());
                      const s=p.closest('[data-reader-scroll]'),v=s.getBoundingClientRect();
                      const top=Math.min(...boxes.map(r=>r.top)), bottom=Math.max(...boxes.map(r=>r.bottom));
                      s.scrollBy({top:(top+bottom-v.top-v.bottom)/2,behavior:'instant'});
                      return {scale:z,top,bottom,port:[v.top,v.bottom]};
                    }""",[ids,eq,tag=='02'])
                position()
                page.wait_for_timeout(500)
                save(out/f'{tag}-page.json',page.evaluate('n=>attentionBaseline.snapshot(n)',n))
                save(out/'requests.json',page.evaluate('qaRequests'))
                if eq:
                    comparisons=paper.evaluate("""(p,rects)=>{
                        const a=p.querySelector('.paper-background'),b=p.closest('.page-pair').querySelector('.pdf-page>canvas'),
                            t=p.querySelector('.paper-typeset'),base=t.getBoundingClientRect(),
                            z=parseFloat(t.style.transform.slice(6)),r=a.width/parseFloat(t.style.width),
                            port=p.closest('[data-reader-scroll]').getBoundingClientRect();
                        let fiber=p[Object.keys(p).find(k=>k.startsWith('__reactFiber$'))];
                        while(fiber && !fiber.memoizedProps?.layout)fiber=fiber.return;
                        return rects.map(([x,y,right,bottom])=>{
                            const coords=[Math.floor(x*r),Math.floor(y*r),Math.ceil((right-x)*r),Math.ceil((bottom-y)*r)];
                            const pixels=c=>c.getContext('2d').getImageData(...coords).data;
                            const src=pixels(b),copy=pixels(a);
                            const eq=fiber.memoizedProps.layout.displayEquations.find(
                                e=>e.x>=x && e.y>=y && e.x+e.w<=right && e.y+e.h<=bottom);
                            if(!eq)throw Error('Expected complete original equation');
                            const overlaps=[...p.querySelectorAll('section,section>button')].filter(s=>{
                                const box=s.getBoundingClientRect();
                                return box.width && box.left<base.left+(eq.x+eq.w)*z && box.right>base.left+eq.x*z &&
                                    box.top<base.top+(eq.y+eq.h)*z && box.bottom>base.top+eq.y*z;
                            }).map(s=>s.dataset.block||s.textContent);
                            return {same:src.every((v,i)=>v===copy[i]),ink:src.some((v,i)=>i%4===0 && v<150),
                                fullyInView:base.top+y*z>=port.top && base.top+bottom*z<=port.bottom,
                                overlaps};
                        });
                    }""",eq)
                    save(out/f'{tag}-equations.json',comparisons)
                    assert all(c['same'] and c['ink'] and not c['overlaps'] and c['fullyInView'] for c in comparisons)
                if args.zoom_film:
                    prefixes=['We call our particular','To illustrate why']
                    recording=True
                    cdp.send('Page.startScreencast',{'format':'png','maxWidth':1800,'maxHeight':1100})
                    page.evaluate("pre=>{window.qaZoomStart=qaRequests.length;window.qaZoom=null;attentionBaseline.observe(4,pre,38000).then(trace=>window.qaZoom=trace)}",prefixes)
                    page.wait_for_timeout(700)
                    for label in ['放大','缩小']:
                        page.get_by_role('button',name=label,exact=True).click()
                        ready()
                        page.wait_for_timeout(600)
                    position()
                    for _ in range(100):
                        page.wait_for_timeout(450)
                        if page.evaluate('Boolean(window.qaZoom)'):break
                    else:raise RuntimeError('Zoom observation did not complete')
                    cdp.send('Page.stopScreencast')
                    recording=False
                    trace=page.evaluate('({...qaZoom,timeOrigin:performance.timeOrigin,newRequests:qaRequests.slice(qaZoomStart)})')
                    assert film
                    frames=[]
                    timeline=[]
                    for ts,data in film:
                        digest=hashlib.sha256(data.encode()).hexdigest()
                        if timeline and timeline[-1]['digest']==digest:continue
                        raw=base64.b64decode(data)
                        file=f'frame-{len(timeline):03}.png'
                        (out/file).write_bytes(raw)
                        timeline.append({'epochSeconds':ts,'digest':digest,'file':file})
                        im=Image.open(io.BytesIO(raw)).convert('RGB')
                        im.thumbnail((1150,790))
                        frames.append(im)
                    duration=[max(20,round((b['epochSeconds']-a['epochSeconds'])*1000)) for a,b in zip(timeline,timeline[1:])]
                    frames[0].save(out/'zoom.webp',save_all=True,append_images=frames[1:],duration=duration+[30000],lossless=True,loop=1)
                    save(out/'zoom-trace.json',dict(trace=trace,compositorFrames=timeline))
                elif args.fill:
                    fresh=TMP/'attention-T4/fresh-api.json'
                    db=json.loads(fresh.read_text('utf8')) if fresh.exists() else {}
                    for r in page.evaluate('qaRequests'):
                        if r['source']=='T4 live API':
                            key=json.dumps([r['q'].get(k,'') for k in ('text','context_before','context_after')],separators=(',',':'),ensure_ascii=False)
                            db[key]=[r['value'],'T4 live API']
                    save(fresh,db)
                elif args.inspect:
                    capture_element(paper.locator(f'[data-block="{ids[0]}"]') if ids else paper,out/f'{tag}-reader.png')
                elif args.variant or args.grad:
                    section=paper.locator(f'[data-block="{ids[0]}"]')
                    state=section.evaluate("""s=>{const m=s.querySelector(':scope > div > div'),r=s.getBoundingClientRect(),siblings=[...s.parentNode.querySelectorAll('section')].filter(o=>o!==s && o.getBoundingClientRect().left<r.right && o.getBoundingClientRect().right>r.left && o.getBoundingClientRect().top>=r.top);return {width:s.style.width,room:s.style.height,content:m.textContent,font:m.style.fontSize,height:m.offsetHeight,folded:!!s.querySelector(':scope > button'),gapBelow:Math.min(...siblings.map(o=>o.getBoundingClientRect().top-r.bottom))}}""")
                    block=next(s['block'] for s in snap['segments'] if s['block']['id']==ids[0])
                    floor=max(8 if block['role'] in ('footnote','caption') else 9,block['font']*.9)
                    assert float(state['font'][:-2])+.0001>=floor
                    state['sourceWidth']=block['w']
                    state['minimumFont']=floor
                    state['scale']=snap['scale']
                    if tag=='09':
                        # Independent check using the first prose block below the title
                        # and the painted source, including the borrowed vertical band.
                        column=min((s['block'] for s in snap['segments'] if s['block']['role']=='body'
                                    and abs(s['block']['x']-block['x'])<3 and s['block']['y']>block['y']),
                                   key=lambda b:b['y'])
                        available=column['x']+column['w']-block['x']
                        state['columnWidthFromAnchor']=available
                        state['neighbor']=column['id']
                        state['borrowedRegionInkPixels']=section.evaluate("""(s,[b,w])=>{
                            const canvas=s.closest('.page-pair').querySelector('.pdf-page>canvas');
                            const ratio=canvas.width/parseFloat(s.closest('.paper-typeset').style.width);
                            const x=Math.ceil((b.x+b.w+1)*ratio),y=Math.ceil(b.y*ratio);
                            const data=canvas.getContext('2d').getImageData(x,y,Math.floor((b.x+w)*ratio)-x,
                                Math.floor((b.y+b.h+(b.extraHeight||0))*ratio)-y).data;
                            let ink=0;for(let i=0;i<data.length;i+=4)if(data[i]<235 && data[i+3])ink++;
                            return ink;
                        }""",[block,available])
                        assert state['borrowedRegionInkPixels']==0
                        if args.check:assert abs(float(state['width'][:-2])-available)<.01
                    state['ink']=section.locator(':scope > div canvas').evaluate_all(
                        "cs=>cs.map(c=>({label:c.getAttribute('aria-label'),pixels:c.toDataURL()}))")
                    if tag=='09' and args.check:
                        trace=page.evaluate('([n,pre])=>attentionBaseline.observe(n,pre,30000)',[n,prefixes])
                        save(out/f'{tag}-stable.json',trace)
                        # This paired-content check verifies stable folding, separately
                        # from the no-input idle trials. Hover may change the outline.
                        assert len(trace['events'])==1 and trace['frames']>30
                        assert all(event['type']=='pointermove' for event in trace['inputs'])
                    capture_element(section,out/f'{tag}.png')
                    if state['folded']:
                        section.get_by_text('展开全文',exact=True).evaluate('e=>e.click()')
                        dialog=section.locator('dialog')
                        state['expanded']=dialog.locator('p').text_content()
                        expanded_ink=dialog.locator('p canvas').evaluate_all(
                            "cs=>cs.map(c=>({label:c.getAttribute('aria-label'),pixels:c.toDataURL()}))")
                        assert expanded_ink==state['ink']
                        capture_element(dialog,out/f'{tag}-expanded.png')
                        dialog.get_by_text('关闭全文').evaluate('e=>e.click()')
                    for formula in state['ink']:
                        formula['sha256']=hashlib.sha256(base64.b64decode(formula.pop('pixels').split(',')[1])).hexdigest()
                    save(out/f'{tag}-fit.json',state)
                    if tag=='09':
                        assert state['content']==(SHORT if args.variant=='short' else LONG)
                        assert state['gapBelow']>=-.1
                        if args.check:
                            assert state['folded']==(args.variant=='long')
                            if state['folded']:assert state['expanded']==LONG
                    if tag=='04':assert state['folded'] and state['expanded']==state['content']
                    if tag=='control':assert not state['folded']
                    if args.grad:
                        assert state['folded']==(args.grad=='long') and state['ink']
                        if state['folded']:assert state['expanded'].count('逐一对照')==18
                else:
                    for trial in range(1,args.rounds+1):
                        if args.trials and trial not in args.trials:continue
                        if trial==2:
                            paper.evaluate("p=>p.closest('[data-reader-scroll]').scrollBy(0,45)")
                            page.wait_for_timeout(250)
                            position()
                        if trial==3:
                            for label in ['放大','缩小']:
                                page.get_by_role('button',name=label,exact=True).click()
                                ready()
                            position()
                        ready()
                        page.wait_for_timeout(650)
                        # Clip screenshots to the current reader viewport, excluding toolbar/cursor.
                        clip=paper.evaluate("""p=>{const r=p.getBoundingClientRect(),v=p.closest('[data-reader-scroll]').getBoundingClientRect(),x=Math.ceil(Math.max(0,v.left,r.left)),y=Math.ceil(Math.max(0,v.top,r.top));return {x,y,width:Math.floor(Math.min(innerWidth,r.right,v.right)-x),height:Math.floor(Math.min(innerHeight,r.bottom,v.bottom)-y)}}""")
                        page.evaluate("([n,pre,ms])=>{window.qaTrace=null;window.qaStart=qaRequests.length;attentionBaseline.observe(n,pre,ms).then(r=>window.qaTrace=r)}",[n,prefixes,args.seconds*1000])
                        frames=[]
                        while not page.evaluate('!!window.qaTrace'):
                            stamp=page.evaluate('performance.now()')
                            shot=snapshot(clip)
                            if not shot:
                                page.wait_for_timeout(1000)
                                continue
                            digest=hashlib.sha256(shot).hexdigest()
                            if not frames or frames[-1][1]!=digest:
                                (out/f'{tag}-{trial}-{len(frames)}.png').write_bytes(shot)
                            frames.append([stamp,digest])
                            page.wait_for_timeout(350)
                        trace=page.evaluate('({...qaTrace,newRequests:qaRequests.slice(qaStart)})')
                        trace.update(pixelFrames=frames,clip=clip,equationRects=eq)
                        save(out/f'{tag}-{trial}.json',trace)
                        print(tag,trial,len(trace['events']),len(set(f[1] for f in frames)),flush=True)
                page.get_by_role('button',name='退出对照').click()

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('exe',type=Path)
    ap.add_argument('out')
    ap.add_argument('--only',nargs='+')
    ap.add_argument('--variant',choices=['short','long','footnote'])
    ap.add_argument('--rounds',type=int,default=3)
    ap.add_argument('--trials',type=int,nargs='+')
    ap.add_argument('--seconds',type=int,default=30)
    ap.add_argument('--fill',action='store_true')
    ap.add_argument('--grad',choices=['normal','long'])
    ap.add_argument('--inspect',action='store_true')
    ap.add_argument('--zoom-film',action='store_true')
    ap.add_argument('--check',action='store_true')
    capture(ap.parse_args())
