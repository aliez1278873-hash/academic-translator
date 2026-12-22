"""Compare native reader canvases against independent display-math rectangles."""
import argparse
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from attention_desktop_baseline import collect, save
from verify_packaged_reading import open_reader
from verify_parallel_reader import center_original


# Points in the upright source crop, including equation numbers and outer ink.
CASES = {
    "attention": {
        4: [("03", [217,462,506,494], ["In practice,", "The two most commonly"])],
        5: [("05", [184,142,430,180], ["Multi-head attention allows","Where the projections"]),
            ("06", [224,564,506,582], ["In addition to attention","While the linear transformations"])],
        6: [("08", [222,332,393,369], ["In this work, we use sine","where "])],
        7: [("10", [160,614,506,634], ["We used the Adam","This corresponds to increasing"])],
    },
    "gradcam": {4:[("control", [345,635,537,697], ["As shown in Fig.","During computation"])]},
}


def set_zoom(page, n, zoom):
    # Use the normal toolbar's bounded 15% steps. Batch them before the next paint.
    page.evaluate("""z=>{
        const inc=document.querySelector('button[aria-label="放大"]');
        const dec=document.querySelector('button[aria-label="缩小"]');
        for(let i=0;i<35;i++) (z===1?dec:inc).click();
        for(let i=0;i<(z===1?5:20);i++) (z===1?inc:dec).click();
    }""",zoom)
    target=page.locator(f'.pdf-page[data-page-number="{n}"]')
    target.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_function("""([n,z])=>{
        const row=document.querySelector('.pdf-page[data-page-number="'+n+'"]')?.parentElement;
        const typeset=row?.querySelector('.paper-typeset'), original=row?.querySelector('.pdf-page > canvas');
        const bg=row?.querySelector('.paper-background');
        return typeset && Math.abs(parseFloat(typeset.style.transform.slice(6))-z)<.001 &&
            Math.abs(original.width/parseFloat(typeset.style.width)/devicePixelRatio-z)<.003 &&
            bg.width===original.width && !row.querySelector('.segment-pending') && row.querySelector('dialog');
    }""",arg=[n,zoom],timeout=180000)


def capture(page, n, snap, out, cases):
    for zoom in (1,2):
        set_zoom(page,n,zoom)
        sheet=page.locator(f'.pdf-page[data-page-number="{n}"]').locator("..").locator(".translation-paper")
        for case, rect, neighbors in cases[n]:
            result=sheet.evaluate("""(paper,rect)=>{
                const row=paper.closest('.page-pair'), orig=row.querySelector('.pdf-page > canvas');
                const bg=paper.querySelector('.paper-background'), typeset=paper.querySelector('.paper-typeset');
                const [x,y,r,b]=rect, ratio=bg.width/parseFloat(typeset.style.width);
                const left=Math.floor(x*ratio),top=Math.floor(y*ratio),w=Math.ceil(r*ratio)-left,h=Math.ceil(b*ratio)-top;
                const pair=document.createElement('canvas'); pair.width=w*2+2;pair.height=h;
                const ctx=pair.getContext('2d');
                ctx.drawImage(orig,left,top,w,h,0,0,w,h);ctx.drawImage(bg,left,top,w,h,w+2,0,w,h);
                const a=ctx.getImageData(0,0,w,h).data,c=ctx.getImageData(w+2,0,w,h).data;
                let changed=0,ink=0;
                for(let i=0;i<a.length;i+=4){
                    if(a[i]<240||a[i+1]<240||a[i+2]<240) ink++;
                    if(a[i]!==c[i]||a[i+1]!==c[i+1]||a[i+2]!==c[i+2]||a[i+3]!==c[i+3]) changed++;
                }
                const pos=bg.getBoundingClientRect(),source=orig.getBoundingClientRect(),s=pos.width/parseFloat(typeset.style.width);
                let fiber=paper[Object.keys(paper).find(k=>k.startsWith('__reactFiber$'))];
                while(fiber && !fiber.memoizedProps?.layout) fiber=fiber.return;
                const equations=fiber.memoizedProps.layout.displayEquations.filter(e=>e.x>=x && e.y>=y && e.x+e.w<=r && e.y+e.h<=b);
                if(equations.length!==1) throw Error('Expected one complete equation region inside the independent crop');
                const eq=equations[0];
                const overlay=[...paper.querySelectorAll('section, section > button, .inline-formula, .paper-notice')].filter(el=>{
                    const q=el.getBoundingClientRect();
                    return q.width && q.height && q.right>pos.left+eq.x*s && q.left<pos.left+(eq.x+eq.w)*s &&
                        q.bottom>pos.top+eq.y*s && q.top<pos.top+(eq.y+eq.h)*s;
                }).map(el=>[el.tagName,el.textContent?.slice(0,40)]);
                return {rect,equation:eq,scale:s,dpr:devicePixelRatio,changed,ink,overlay,
                    verticalOffset:pos.top-source.top,widthDifference:pos.width-source.width,
                    pixels:[left,top,w,h],png:pair.toDataURL().split(',')[1]};
            }""",rect)
            name=f'{case}-{zoom}x'
            (out/f'{name}.png').write_bytes(base64.b64decode(result.pop('png')))
            current=page.evaluate("n=>attentionBaseline.snapshot(n)",n)
            result['neighbors']=[]
            for prefix in neighbors:
                seg,=[s for s in current['segments'] if s['block']['text'].startswith(prefix)]
                assert seg['display']['text'] and seg['fullText'] and seg['display']['text']!=seg['block']['text']
                result['neighbors'].append(seg)
            save(out/f'{name}.json',result)
            assert result['changed']==0 and result['ink']>50 and not result['overlay'], name
            assert abs(result['verticalOffset'])<=1 and abs(result['widthDifference'])<=1, result


def check_prior(pw,args):
    """Read the frozen T1 executable's analyzer output using archived T0 responses."""
    root=args.out.parent
    log=root.parent/'attention-T0-live/desktop/translations.jsonl'
    responses={r['input']['text']:r['output'] for r in map(json.loads,log.read_text('utf8').splitlines()) if r['status']==200}
    args.out.mkdir(exist_ok=True)
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp, open_reader(pw,Path(tmp),exe=args.exe.resolve()) as page:
        page.evaluate("""archive=>{
            const fetch=window.fetch.bind(window);
            window.fetch=(url,init)=>{
                if(!String(url).endsWith('/translate/layout-block')) return fetch(url,init);
                const value=archive[JSON.parse(init.body).text];
                return Promise.resolve(new Response(JSON.stringify(value||{}),{status:value?200:422,
                    headers:{'Content-Type':'application/json'}}));
            };
        }""",responses)
        page.evaluate(Path(__file__).with_name('attention_trace.js').read_text('utf8'))
        page.locator('#open-pdf-input').set_input_files(args.pdf)
        reference=json.loads((root/'before-attention.json').read_text('utf8'))
        for n,targets in CASES['attention'].items():
            center_original(page,n)
            page.get_by_role('button',name='正文翻译',exact=True).click()
            page.wait_for_function("""n=>document.querySelector('.pdf-page[data-page-number="'+n+'"]')
                ?.parentElement.querySelector('.translation-paper section dialog')""",arg=n)
            snap=page.evaluate('n=>attentionBaseline.snapshot(n)',n)
            for _,(x,y,r,b),_ in targets:
                old=[a['text'] for a in reference[str(n)]['blocks'] if x<=a['x']<r and y<=a['y']<b]
                assert old and all(any(s['block']['text']==text for s in snap['segments']) for text in old)
            save(args.out/f'page-{n:02}.json',snap)
            page.get_by_role('button',name='退出对照').click()


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('paper',choices=CASES)
    for opt in ('pdf','exe','out'):
        ap.add_argument(opt,type=Path)
    ap.add_argument('--prior',action='store_true')
    args=ap.parse_args()
    cases=CASES[args.paper]
    with sync_playwright() as pw:
        if args.prior:
            check_prior(pw,args)
            raise SystemExit(0)
        collect(pw,args.pdf.resolve(),args.exe.resolve(),args.out.resolve(),configured_api=True,
                target_pages=list(cases),inspect=lambda p,n,s,o:capture(p,n,s,o,cases))
