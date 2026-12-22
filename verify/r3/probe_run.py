"""Single-batch T1.4A offline replay. Run from repository root with explicit parent, PDF and R2 build."""
import argparse
from collections import Counter
from datetime import datetime
import importlib.util
from importlib.metadata import version
import json
from pathlib import Path
import secrets
import subprocess
from types import SimpleNamespace
import run_manager as rm
from run_manager import check, sha, save, R3, HERE, REPO
from baseline import csv_file, read
from probe_browser import FRONT, replay
from probe_ink import analyze
from probe_map import bind, components, keys
from trace_source import sources
from playwright.sync_api import sync_playwright


def failures(calls, events):
    # Import only the dependency-free limiter. Use a private clock; never import settings.
    src=REPO/'academic-translator/backend/app/services/rate_limit.py'
    spec=importlib.util.spec_from_file_location('isolated_limits',src)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    burst=mod.SlidingWindowLimiter(8,10)
    minute=mod.SlidingWindowLimiter(30,60)
    predicted={}
    for i,row in enumerate(calls,1):
        if row.get("blocked"):
            continue
        mod.time=SimpleNamespace(time=lambda:row['time']/1000)
        allow,delay=burst.check()
        rule="burst"
        if allow:
            allow,delay=minute.check()
            rule="minute"
        check((not allow)==(row["status"]==429),"window simulation divergence at "+str(i))
        if not allow:
            predicted[i]=(rule,delay)
    results=[]
    for e in events:
        if not e.get("fail"):continue
        a,b=e['calls']
        x,y=a['row'],b['row']
        check(a['status']==429 and a['code']=='rate_limited' and b["blocked"] and b["status"] is None,
              "wrong failure type")
        c,d=calls[x-1],calls[y-1]
        rule,wait=predicted[x]
        results.append(dict(block=e["id"],paragraph=e["matches"][0]["paragraph"],chars=len(keys(e["matches"])),
            http_row=x,status=a['status'],code=a['code'],duration_ms=round(c['ms'],2),blocked_row=y,
            elapsed_ms=round(d['time']-c['time'],2),retry_blocked=True,simulated_window=rule,
            simulated_wait_s=round(wait,4),origin='unrecorded',evidence=e['call_source']))
    check(len(predicted)==len(results),"extra 429")
    return results


def report_view(dest,prior,pages):
    objects={}
    for d in pages:
        for z in d["nodes"]+d["keep"]+d["images"]:
            obj=dict(z)
            if "reason" in z:
                obj["sourceLines"]=next((x["lines"] for x in d["displays"] if x["id"]==z.get("source")),[z.get("source")])
            objects[z["id"]]=obj
    edges=[e for d in pages for e in d['edges']]
    data=dict(id=dest.name,edges=edges,objects=objects,groups=components(edges),
              lines={l["id"]:l for d in pages for l in d["lines"]},tails=[t for d in pages for t in d["tails"]])
    script=(HERE/'templates/probe_view.js').read_text("utf8")
    orig=(prior/"index.html").read_text("utf8")
    check(orig.count("</html>")==1,"parent markup")
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
    html=orig.replace("</html>",'<script type="application/json" id="probeData">'+raw+'</script><script>'+script+'</script></html>')
    with (dest/"index.html").open('x',encoding="utf8") as file:file.write(html)


def verify_view(file):
    with sync_playwright() as pw:
        opt={} if Path(pw.chromium.executable_path).is_file() else {"channel":"chrome"}
        browser=pw.chromium.launch(**opt,headless=True,args=["--disable-background-networking"])
        ctx=browser.new_context(offline=True,viewport={"width":1440,"height":960})
        p=ctx.new_page()
        p.set_default_timeout(3500)
        errors=[]
        p.on('pageerror',lambda error:errors.append(str(error)[:100]))
        p.on('request',lambda req:errors.append('remote') if not req.url.startswith(('file:','data:')) else None)
        p.goto(file.resolve().as_uri())
        q=p.locator
        check(not errors,"viewer errors "+str(errors))
        cases=[]
        for item in q('[data-edge]').all():
            item.click()
            q('#probe canvas[data-ready]').wait_for(state="visible")
            name=item.get_attribute("data-edge")
            check(name.split('-')[0] in q('#probe .detail').inner_text() and q('#probe canvas').count()==2,"wrong event view")
            cases.append(name)
        check(len(set(cases))==31,"edge view")
        q('.graphBtn').click()
        groups=q('#probe .flowline').count()
        q('.graphNode').first.click()
        q('.tailsBtn').click()
        check(q('#probe .detail .card').count()==3,"short texts")
        q('#probe .detail button').first.click()
        check(q('#pageNum').inner_text().startswith('5') and q('#thumbs button').count()==9,"source jump")
        q('#openProbe').click()
        q('#probe .list button').first.click()
        q('#probe .detail button').first.click()
        q('#probe .detail button').nth(1).click()
        q('#probe .closeBtn').click()
        for item in q("#thumbs button").all():
            item.click()
            q('#work img').first.evaluate('img=>img.decode()')
        check(not errors,'browser errors')
        browser.close()
        return dict(status='PASS',edges=cases,groups=groups,tails=3,pages=9,externalRequests=0)


def export(dest,pages,events,calls):
    edges=[e for d in pages for e in d['edges']]
    rows=[]
    for d in pages:
        obs={o["id"]:o for o in d["nodes"]+d["images"]+d["keep"]}
        for e in d["edges"]:
            z=obs[e["block"]]
            o=obs[e["other"]]
            s=e["separation"]
            r=e["raster"]
            rows.append(dict(历史对照=z["historicalComparison"],页=d["page"],候选=z["id"],障碍=o["id"],
                主段=z["paragraphs"],字符=z["chars"],类型=e["kind"],首命中=e["trigger"],双向首命中=e["mutual"],
                同段候选=e["sameParagraph"],障碍来源=o.get("source",o.get("lines")),障碍去向=o["outcome"],
                全部相交=z["intersections"],外扩邻居=z["nearErase"],仅外扩接触像素=z["eraseOnly"],
                宽pt=e["width"],高pt=e["height"],面积=e["area"],
                非白144=r['144']['nonwhite'],非白216=r['216']['nonwhite'],非白432=r['432']['nonwhite'],
                就近取整216=r['216']['nearest'],候选墨迹432=s['a'],障碍墨迹432=s['b'],共享文字像素432=s['fullShared'],
                可分隔空行=len(s["separatorRows"]),模拟擦除触及对方像素=s['otherInsideHypotheticalErase'],
                原框=z["original"],碰撞框=z["box"],擦除框=z["erase"],若接纳外扩擦除框=z["paddedErase"],
                障碍原框=o.get("original",o["box"]),障碍框=o["box"],障碍若接纳外扩擦除框=o.get("paddedErase"),
                交叠带=e["intersection"],当前文字=z["text"],障碍文字=o.get("text"),证据=e["id"]))
    primary=[r for r in rows if r["首命中"]]
    csv_file(dest/"first.csv",primary)
    csv_file(dest/"edges.csv",rows)
    save(dest/'graph.json',dict(components=components(edges),links=[{k:e[k] for k in [
        'id','page','block','other','trigger','mutual','kind','sameParagraph']} for e in edges]))
    csv_file(dest/"parity.csv",[dict(page=c["page"],item=c["item"],original=c.get("original","internal"),
        off=c["off"],on=c["on"],status="PASS") for d in pages for c in d["checks"]])
    csv_file(dest/"pages.csv",[d['counts'] for d in pages])
    csv_file(dest/"gaps.csv",[t for d in pages for t in d["tails"]])
    csv_file(dest/"candidates.csv",[dict(page=d["page"],id=z["id"],status=z["outcome"],paragraphs=z["paragraphs"],
        ranges=z["matches"],chars=z["chars"],lines=z["lines"],start=z["start"],end=z["end"],
        role=z["role"],first=z.get('first'),others=z['intersections'][1:],comparison=z["historicalComparison"])
        for d in pages for z in d["nodes"]])
    failed=failures(calls,events)
    csv_file(dest/"failures.csv",failed)
    counts=sum((Counter(d['counts']) for d in pages),Counter())
    counts.pop("page")
    check((counts["main"],counts['excluded'],counts['associated'],counts['retained'],counts['issues'])==
          (24507,2440,22044,23,19),'changed totals')
    check(sum(x["chars"] for x in failed)==1099 and len(failed)==6,'failure join')
    for d in pages:
        if d['tasks']:
            test=d['probes']
            check(test['noContext'] and test["rate_limited"]==dict(count=3,delays=[10000,60000],error="rate_limited")
                and test["bad_response"]==dict(count=1,delays=[],error="bad_response"),'mock scheduler')
    return dict(counts=counts,historicalFailed=sum(x["chars"] for x in failed),
        historicalNonempty=len(set().union(*(keys(e["matches"]) for e in events if e.get('full') or e.get('snapshot')))),
        unorderedPairs=len({tuple(sorted([e['block'],e['other']])) for e in edges}),
        mutualPairs=sum(e["mutual"] for e in edges)//2,
        below031=sum(row["页"]==7 and row["高pt"]<.31 for row in primary),
        allWhite={dpi:sum(not row['非白'+dpi] for row in primary) for dpi in ['144','216','432']},
        whiteChars216=sum(row['字符'] for row in primary if row['非白216']==0),
        firstExposure=sum(bool(row["模拟擦除触及对方像素"]) for row in primary),
        anyExposure=len({row["候选"] for row in rows if row["模拟擦除触及对方像素"]}),
        shared=sum(row["共享文字像素432"] for row in rows),qualityVerdict=None)


def run(pdf,build,parent):
    prior,seal=rm.paths(R3,parent)
    check(rm.validate(R3,parent,build)['status']=='PASS',"parent not sealed")
    prev=read(prior/'expected.json')
    check(prev["version"]=="alexnet-v1.2" and prev["source_batch"]=="live" and prev['pdf_sha256']==sha(pdf),"input identity")
    pages=prev['pages']
    env=rm.environment()
    env.update(node=subprocess.check_output(['node','-v']).decode().strip(),numpy=version("numpy"),
        esbuild=read(FRONT/'node_modules/esbuild/package.json')['version'],
        poppler=subprocess.run(['pdftoppm','-v'],capture_output=True,text=True).stderr.splitlines()[0])
    check(not subprocess.check_output(['git','diff','archive-r2-20261213','--','academic-translator']),"application changed")
    check(not subprocess.check_output(['git','ls-files','--others','--exclude-standard','--','academic-translator']),"untracked application files")
    env["source_files"]={f.relative_to(REPO).as_posix():sha(f)
        for f in list((FRONT/'src/services').glob("*.ts"))+list((FRONT/'src/components/PdfViewer').glob("*.tsx"))+
        [FRONT/'src/types/index.ts',FRONT/'src/styles/pdfTextLayer.css']+
        [REPO/'academic-translator/backend/app'/f for f in ['config.py','api/translate.py','errors.py',
        'services/deepseek_client.py','services/prompts.py','services/translation_service.py','services/rate_limit.py']]}
    ident="R3-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+env["commit"][:8]+"-"+secrets.token_hex(4)
    inputs=prev['input_sha256']
    base=R3/'baseline/alexnet'
    ann=R3/'baseline'/prev['version']/'annotations'
    live=base/'historical/live'
    files=['metadata.json','pages.csv','parity.csv','first.csv','edges.csv','candidates.csv','failures.csv','checks.json',
           'graph.json','gaps.csv','summary.json','index.html','view-check.json']+[f'page-{n}.json' for n in pages]
    required={f"runs/{ident}/{name}":ident for name in files}
    required.update({k:prev["required"][k] for k in inputs})
    items=['source','parity','provenance','ink','historical-comparison','mock','offline-view']
    baseInfo={k:prev[k] for k in ['pdf_sha256','build','version']}
    baseInfo.update(mode="offline-baseline")
    dest=rm.start(R3,ident,dict(**baseInfo,environment=env,pages=pages,items=items,required=required,
        parent_run=parent,parent_seal=sha(seal),baseline="baseline",imports=prev['imports'],
        scope="T1.4A offline source diagnostics; mock transport only",input_sha256=inputs))
    print(ident,flush=True)
    try:
        events=read(prior/'events.jsonl')
        doc=read(base/'source/document.json')
        glyphs=read(base/'source/glyphs.jsonl')
        regions,_=sources(ann,base)
        first=read(live/'live-1.json')
        scale=float(first['scale'][6:-1])
        dpr=first['dpr']
        info,scenes=replay(pdf,pages,scale,dpr)
        save(dest/'metadata.json',dict(**info,run=ident,parent=parent,mode='offline',engine=None,
            settings=dict(contextChars=400,sendContext=True,enableCache=False,requestTimeoutMs=90000),
            transport="synthetic; no API, cache or user profile"))
        for d in scenes:
            n=d['page']
            hist=read(live/f'live-{n}.json')
            check(hist['scale']==first['scale'] and hist["dpr"]==dpr,"mixed display settings")
            bind(d,hist,events,regions,scale*dpr)
            analyze(pdf,d,base/f'source/p{n}.png',glyphs,doc["pages"][n-1]["text_shows"],scale*dpr)
            for t in d["tails"]:
                t["description"]={"noAnchor":"短词与下标同行。无锚点且未延续，进入保护集合。",
                    "noProse":"满足延续，缺少普通词，未命中正文特例。数字尾行进入保护集合。"}[t["cause"]]
            save(dest/f'page-{n}.json',dict(**d,pdf=sha(pdf),run=ident))
        from probe_tests import injections
        save(dest/"checks.json",injections(scenes,live,events,regions,scale*dpr))
        summary=export(dest,scenes,events,read(live/'live-calls.json'))
        check(summary["historicalNonempty"]==20945,"historical display discrepancy")
        save(dest/'summary.json',dict(**summary,run=ident,parent=parent))
        report_view(dest,prior,scenes)
        save(dest/'view-check.json',verify_view(dest/'index.html'))
        evidence=[]
        for k,batch in required.items():
            h=sha(rm.within(R3,k))
            check(k not in inputs or inputs[k]==h,"input changed")
            evidence.append(dict(path=k,run_id=ident,batch=batch,sha256=h))
        check(rm.validate(R3,parent)['status']=='PASS' and sha(pdf)==prev['pdf_sha256'],"parent or PDF changed")
        check(env['scripts']==rm.environment()['scripts'] and all(sha(REPO/f)==s for f,s in env["source_files"].items()),"code changed")
    except Exception as exc:
        rm.finish(R3,ident,dict(**baseInfo,status="FAIL",reason=rm.reason(exc),engine=None,completed=[],pages=[],evidence=[]))
        raise
    rm.finish(R3,ident,dict(**baseInfo,status="PASS",reason=None,engine=None,completed=items,pages=pages,evidence=evidence))
    print(rm.validate(R3,ident,build))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pdf",type=Path,required=True)
    cli.add_argument("--build",type=Path,required=True)
    cli.add_argument("--parent",required=True)
    run(**vars(cli.parse_args()))

