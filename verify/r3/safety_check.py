"""Screen all proposed and actual erasures, plus bounded CSS stress cases. No redraw approval."""
from collections import Counter
from pypdf import PdfReader
from playwright.sync_api import sync_playwright
from pathlib import Path
from baseline import read
from trace_source import intersect,in_box
from probe_browser import FRONT
from probe_ink import masks,pixels,extract,intersection,np


def positive(a,b):
    return min(intersect(a,b))>0


def envelope(box,ratio):
    return [v/ratio for v in pixels(box,ratio,1)]


def protected_regions(source,n,shapes):
    for k,x in source.ref.items():
        if x['page']!=n or x['type'] not in ['表格','图片','独立公式','行内公式','脚注标号']:continue
        for rect in x['boxes']:
            yield k,x['type'],rect
            if x['type']=='表格':
                for g in shapes:
                    if g['page']!=n or g['kind'] not in ('LTLine','LTRect'):continue
                    l,t,r,b=g['box']
                    expanded=[l-.2,t-.2,r+.2,b+.2]
                    if positive(rect,expanded):yield g['id'],'表格线',expanded


def own_ink(mask,erase,space):
    crop,image=mask
    yy,xx=np.where(image)
    x=(xx+crop[0]+.5)/6
    y=(yy+crop[1]+.5)/6
    def outside(rects):
        return ~np.logical_or.reduce([(x>=l)&(x<r)&(y>=t)&(y<b) for l,t,r,b in rects])
    residual=outside(erase)
    unavailable=outside(space)
    return dict(total432=len(x),residual=int(residual.sum()),outsideSpace=int(unavailable.sum()),
                overlayRisk=int((residual&~unavailable).sum()))


def risk_scan(source,scenes,pdf,base,ratio):
    doc=PdfReader(pdf)
    meta=read(base/"source/document.json")
    glyphs=read(base/"source/glyphs.jsonl")
    shapes=read(base/"source/graphics.jsonl")
    output=[]
    for d in scenes:
        n=d["page"]
        protected=list(protected_regions(source,n,shapes))
        neighbors=d["nodes"]+d["keep"]+d["images"]
        pairs=[]
        for a in d["nodes"]:
            padded=[envelope(q,ratio) for q in a.get("eraseBands",[a["erase"]])]
            # Deliberately include accepted and rejected, both directions, plus overshoots.
            for o in neighbors:
                if o is a:continue
                if positive(a["box"],o["box"]) or any(positive(q,o["box"]) for q in padded):
                    pairs.append((a,o,padded))
        text={o['id']:o for a,b,_ in pairs for o in (a,b) if 'lines' in o or o.get('source') and o.get('text')}
        # Include isolated blocks. Use source lines for the raster crop even if
        # stale layout geometry omits a whole line.
        lookup={l['id']:l['box'] for l in d['lines']}
        for a in d['nodes']:
            rects=[lookup[k] for k in a['lines']]
            text[a['id']]=dict(a,box=[op(col) for op,col in zip((min,min,max,max),zip(*rects))])
        ink={}
        if text:
            ink=masks(doc.pages[n-1],d,list(text.values()),[g for g in glyphs if g["page"]==n],
                      meta['pages'][n-1]['text_shows'])
        for a in d["nodes"]:
            padded=[envelope(q,ratio) for q in a.get("eraseBands",[a["erase"]])]
            physical=[l['box'] for l in d['lines'] if l['id'] in a['lines']]
            flags=[]
            for k,typ,rect in protected:
                if not any(positive(q,rect) for q in padded):continue
                restore=(typ in ('行内公式','脚注标号') and any(positive(f["box"],rect)
                    and (typ!='脚注标号' or f['label']==source.ref[k]['text']) for f in a['formulas'])) or (
                    typ=='脚注标号' and a['marker']==source.ref[k]['text'] and positive(rect,physical[0]))
                flags.append(dict(id=k,kind=typ,expectedRestoration=restore,box=rect))
            neighbors=[]
            for x,o,boxes in pairs:
                if a!=x:continue
                e=dict(other=o['id'],box=o['box'],outcome=o.get("outcome","protected"),nominal=positive(a['box'],o['box']),
                       eraseContact=any(positive(q,o['box']) for q in boxes),shared=None,eraseInk=None,
                       spaceContact=positive(a["space"],o['box']))
                if a['id'] in ink and o['id'] in ink:
                    primary,other=ink[a['id']],ink[o['id']]
                    common=intersection(primary[0],other[0])
                    e["shared"]=int((extract(primary,common)&extract(other,common)).sum())
                    yy,xx=np.where(other[1])
                    x=(xx+other[0][0]+.5)/6
                    y=(yy+other[0][1]+.5)/6
                    def touched(rects):
                        return int(np.logical_or.reduce([(x>=l)&(x<r)&(y>=t)&(y<b) for l,t,r,b in rects]).sum())
                    e["eraseInk"]=touched(padded)
                    e["lineBandEstimate"]=touched([envelope(q,ratio) for q in physical])
                neighbors.append(e)
            spaces=a.get('spaceBands',[a['space']])
            # Keep exact edge overhangs; flag ink beyond the renderer's
            # pixel envelope independently of its erase bands.
            own=own_ink(ink[a['id']],padded,[envelope(q,ratio) for q in spaces])
            own['nominalOverhang']=own_ink(ink[a['id']],padded,spaces)['outsideSpace']
            output.append(dict(page=n,id=a["id"],accepted=bool(a["accepted"]),erase=padded,space=a["space"],own=own,
                lineBands=physical,neighbors=neighbors,protected=flags,
                risk=bool(own['residual'] or own['outsideSpace']) or any(e.get('eraseInk') or e['shared'] for e in neighbors) or
                any(not f["expectedRestoration"] for f in flags),actualReadability="unverified"))
    return output


def css_probe(scenes):
    """Test controls and space using the deployed stylesheet and synthetic text only."""
    raw=[dict(page=d["page"],id=z["id"],space=z['space'],role=z["role"],font=z["font"])
         for d in scenes for z in d["nodes"]]
    css=FRONT/'src/components/PdfViewer/translationPaper.css'
    with sync_playwright() as pw:
        opt={} if Path(pw.chromium.executable_path).is_file() else {"channel":"chrome"}
        br=pw.chromium.launch(**opt,headless=True,args=['--disable-background-networking'])
        tab=br.new_page(offline=True)
        tab.set_content('<style>*{box-sizing:border-box;border:0}body{margin:0}'+css.read_text('utf8')+'</style>')
        out=tab.evaluate("""blocks=>{
          const metrics=[];
          for(const b of blocks){
            const [x,y,r,t]=b.space,w=r-x,h=t-y;
            const font=Math.max(b.font,['footnote','caption'].includes(b.role)?8:9);
            for (const [test,c] of [['short',6],['middle',60],['long',300]]){
              const section=document.createElement('section');
              section.className='translation-segment';
              section.style.cssText='line-height:1.15;left:'+x+'px;top:'+y+'px;width:'+w+'px;height:'+h+'px;font-size:'+font+'px;font-weight:'+(b.role==='heading'?600:400);
              const span=document.createElement('div');
              span.textContent='离线排版样例'.repeat(c/6);
              section.append(span);document.body.replaceChildren(section);
              const rect=v=>[v.left,v.top,v.right,v.bottom];
              const overflow=span.offsetHeight>h+.5||span.scrollWidth>w+1;
              const item={page:b.page,id:b.id,test,overflow,height:span.offsetHeight,uncut:rect(span.getBoundingClientRect())};
              if(overflow){
                const btn=document.createElement('button');
                const gutter=h<font*1.15||w<font*4;
                btn.className='paper-action'+(gutter?' gutter-action':'');
                btn.textContent='展开全文';section.append(btn);
                span.style.height='0px';span.style.overflow='hidden';
                item.button=rect(btn.getBoundingClientRect());item.gutter=gutter;
              }
              metrics.push(item);
            }
          }
          return metrics
        }""",raw)
        br.close()
    for row in out:
        d=scenes[row['page']-1]
        others=[o for o in d['nodes']+d['keep']+d['images'] if o["id"]!=row["id"]]
        for k in ['button','uncut']:
            row[k+'Overlap']=[o["id"] for o in others if k in row and positive(row[k],o["box"])]
    return out

