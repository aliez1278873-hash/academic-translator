"""Build three ephemeral modules. The app, filesystem caches and model endpoints are never started."""
import hashlib
import json
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
from run_manager import HERE, REPO, check

FRONT = REPO / "academic-translator/frontend"
SVC = FRONT / "src/services"
LIB = FRONT / "node_modules/pdfjs-dist"


def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(',',':')).encode()).hexdigest()


def edit(code, old, new):
    check(code.count(old)==1,"production anchor drift: "+old[:50])
    return code.replace(old,new)


def module(mode):
    src=(SVC/"pageLayout.ts").read_text("utf8")
    if mode=="original":
        return src
    end="  return { width, height, rotation, blocks: accepted"
    snapshot="""  globalThis.witness={items:content.items,runs, ordered,blocks,accepted,
        protection:{keep,images,eq:equations.regions,cells:[...cells],labels:[...figures.labels]},
        placeholders:blocks.map(b=>b.formulas),collisions:reviewReasons};
"""
    if mode=="off":
        return edit(src,end,snapshot+end)
    src=edit(src,end,snapshot+"""  globalThis.provenance=probe.collect({runs,ordered,width,bodySize,anchors,blocks,accepted,
      keep,images,cells,figures,eq:equations,table0,ruled});
"""+end)
    def before(anchor, statement):
        nonlocal src
        src=edit(src,anchor,statement+"\n"+anchor)
    before("  const images: Box[]", "probe=beginProbe(page,content,view);")
    for start,endstr,kind in [
        ('images.push(region);','images.push(region);','form'),
        ('images.push({ x: Math.min',' });','raster'),
        ('images.push({\n        x: boxes','\n      });','recorded')]:
        ix=src.index(start)
        stop=src.index(endstr,ix)+len(endstr)
        src=src[:stop]+"probe.origin.set(images.at(-1),{kind:'"+kind+"',operator:i});"+src[stop:]
    before("      paintedPaths.push(shape);","probe.origin.set(shape,{kind:'paintedPath',operator:i});")
    src=edit(src,'!exteriorKeys.has(textKey)) continue;',"""!exteriorKeys.has(textKey)){
        probe.split(item,[],'figureLabel');continue;}""")
    src=edit(src,"if (!length) continue;","if (!length){probe.split(item,[],'zeroLength');continue;}")
    before('    turned.push({region:area',"""  probe.split(item,[],'turned');
      probe.origin.set(area,{kind:'turned',source:'p'+page.pageNumber+'t'+content.items.indexOf(item)});""")
    src=edit(src,"if (images.some(img => overlaps(img, run))) continue;",
        """if (images.some(img => overlaps(img, run))){
         probe.split(item,[run],'image',images.find(img=>overlaps(img,run)));continue;}""")
    before("      keep.push(run);","probe.split(item,[run],'embedded-expression');")
    before("    runs.push(...parts);","probe.split(item,parts,'runs');")
    before("      if (newNote ||","""probe.cut(last,run,gap,em,newNote,{
      note:newNote,baseline:Math.abs(last.base-run.base)>em*(last.math&&run.math?1.7:1.22),
      space:gap>em*1.65,back:run.x<last.x-em*1.5,
      wrap:gap < -em && Math.abs(last.base-run.base)>em*.8 && !last.math &&
        (!run.math || (last.w>em*4 && run.size>=em*.85))});""")
    before("  const starts = lines.filter","probe.order(lines);")
    before("  if (lines.filter(l => l.x < width * .23","probe.gutter(gutter);")
    before("  const ordered: Line[] = [],","probe.columns();")
    before("    regions.push({...box, lines:ordered","probe.equations.push(ordered);")
    src=edit(src,"for (const line of ruledTableCells(lines, paintedPaths, width, bodySize)) cells.add(line);",
        """const table0=new Set(cells),ruled=[...ruledTableCells(lines, paintedPaths, width, bodySize)];
        for(const line of ruled)cells.add(line);""")
    before("      blocks.push(block);","probe.block(block,pending);")
    before("    if (equations.claimed.has(line))","probe.enter(line,role,inReferences,pending.at(-1));")
    before("    if (inReferences || cells.has(line)",r"""probe.compete(line,prev,{
      atAnchor,atMargin,isCaption,isFoot,heading,continuation:!!continuation,prose,citationTail,
      numericTail:typeof numericTail!=='undefined'&&numericTail,
      frontMatter:!!frontMatter,inReferences,link:linkReference(line),
      continuationChecks:prev?{dx:Math.abs(prev.x-line.x),dxLimit:bodySize*1.5,
      centered:!!continuation && Math.abs(prev.x-line.x)>=bodySize*1.5,
      referenceBoundary:typeof startsReference!=='undefined'&&!!startsReference,
      dy:line.base-prev.base,dyLimit:prev.size*1.46,dSize:Math.abs(line.size-prev.size)}:null
    },{inReferences,cell:cells.has(line),link:linkReference(line),
      margin:atMargin && line.runs.every(r=>neighbors.has(r.str)||/^\d+$/.test(r.str)),
      frontMatter:!!frontMatter,
      noProse:!prose && !(typeof numericTail!=='undefined'&&numericTail) && !(continuation && role==='body'&&(citationTail||line.runs.some(r=>r.math))&&!/[.!?:]$/.test(prev.raw)),
      noAnchor:!atAnchor&&!continuation&&!isCaption&&!isFoot&&!heading},role,nextRole);""")
    before("  flush();\n  if (abstract && titleEnd)", "probe.finish();")
    before("    if (collision) reviewReasons.push","probe.hits.set(block,collision);")
    return src+"\n"+(HERE/"templates/probe.js").read_text("utf8")


def scripts():
    table=(SVC/"tableRegions.ts").read_text("utf8")
    observed=edit(table,"        for (const l of members) cells.add(l);",
        """globalThis.grid.push({rect:[x,top,x+w,bottom],members:members.slice(),caption,grid,splitRows});
           for (const l of members) cells.add(l);""")
    modes=['original','off','on']
    code={mode:module(mode) for mode in modes}
    code["on"]=edit(code["on"],"probe=beginProbe(page,content,view);",
                    "probe=beginProbe(page,content,view);globalThis.grid=probe.grid;")
    code["on"]=edit(code["on"],"'./tableRegions'","'./observed'")
    code.update(observed=observed,tableRegions=table,figureRegions=(SVC/"figureRegions.ts").read_text("utf8"),
                tasks=(SVC/"layoutTranslation.ts").read_text("utf8"))
    shim="""
      export const layoutCache=null,get=()=>{throw Error('cache')},set=get,
        useAppStore={getState:()=>({currentPage:globalThis.n})};
      export async function translateLayoutBlock(payload,opts){
        requests.push({id:globalThis.task,payload,maxRetries:opts.maxRetries});
        if (globalThis.fault) throw {code:globalThis.fault};
        return {parts:Array.from(payload.text.matchAll(/\\[\\[F(\\d+)\\]\\]/g),m=>Number(m[1]))};
      }
      export async function waitForRequest(ms){delays.push(ms)}
    """
    js="""const es=require('esbuild'),fs=require('fs'),input=JSON.parse(fs.readFileSync(0,'utf8'));
      for(const name in input)input[name]=es.transformSync(input[name],{loader:'ts',format:'esm',target:'es2022'}).code;
      process.stdout.write(JSON.stringify(input));"""
    out=json.loads(subprocess.check_output(["node","-e",js],input=json.dumps(code).encode(),cwd=FRONT))
    for k,s in out.items():
        for name in ['idb-keyval','./cacheService','./apiClient','../stores/useAppStore']:
            s=s.replace('"'+name+'"','"/mock"')
        out[k]=s.replace('"pdfjs-dist"','"/pdf.mjs"')
    out["mock"]=shim
    return out


def replay(pdf, pages, scale, dpr):
    code=scripts()
    payload={'/'+k:(s.encode(),'text/javascript') for k,s in code.items()}
    for name in ['pdf.mjs','pdf.worker.mjs']:
        payload['/'+name]=((LIB/'build'/name).read_bytes(),'text/javascript')
    payload['/paper']=(pdf.read_bytes(),'application/pdf')
    payload['/']=(b'<!doctype html><meta charset=utf-8><style>'+
        (FRONT/"src/styles/pdfTextLayer.css").read_bytes()+b'</style><body>', 'text/html')
    origin="http://offline.invalid"
    unexpected=[]
    def serve(route):
        url=route.request.url
        if url.startswith(origin+"/") and url[len(origin):] in payload:
            data,mime=payload[url[len(origin):]]
            route.fulfill(body=data,content_type=mime)
        else:
            unexpected.append(route.request.resource_type)
            route.abort()
    with sync_playwright() as pw:
        opt={} if Path(pw.chromium.executable_path).is_file() else {'channel':'chrome'}
        browser=pw.chromium.launch(**opt,headless=True,args=['--disable-background-networking'])
        try:
            ctx=browser.new_context(offline=True,service_workers="block",device_scale_factor=dpr)
            ctx.route("**/*",serve)
            tab=ctx.new_page()
            tab.goto(origin+'/')
            info=tab.evaluate("""async () => {
              const pdf=await import('/pdf.mjs'); window.pdf=pdf;
              pdf.GlobalWorkerOptions.workerSrc='/pdf.worker.mjs';
              window.doc=await pdf.getDocument({data:new Uint8Array(await (await fetch('/paper')).arrayBuffer())}).promise;
              return {version:pdf.version,pages:doc.numPages,fingerprint:doc.fingerprints[0]};
            }""")
            check(info["pages"]==len(pages),"page set changed")
            info.update(browser=browser.version,scale=scale,dpr=dpr,modules={k:digest(s) for k,s in code.items()})
            results=[]
            for n in pages:
                raw=tab.evaluate((HERE/'templates/replay.js').read_text("utf8"),[n,scale])
                result=json.loads(raw)
                keys=['items','runs','ordered','blocks','accepted','protection','placeholders','collisions','tasks','layout']
                comparisons=[]
                for k in keys:
                    row={m:digest(result[m][k]) for m in ('original','off','on') if k in result[m]}
                    check(len(row)>=2 and len(set(row.values()))==1,f"instrumentation changed page {n} {k}")
                    comparisons.append(dict(page=n,item=k,**row))
                results.append(dict(page=n,**result['trace'],layout=result['on']['layout'],
                    tasks=result['on']['tasks'],checks=comparisons,probes=result['probes']))
            check(not unexpected,"unlisted resource attempted")
            return info, results
        finally:
            browser.close()

