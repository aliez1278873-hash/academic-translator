"""Offline, source-relative coverage. History requires an independently sealed strict capture."""
import argparse
import json
from pathlib import Path
import sys
from datetime import datetime
import secrets
import subprocess
from baseline import read,csv_file
import run_manager as rm
from run_manager import HERE,R3,REPO,sha,check,save
from probe_browser import replay,FRONT
from probe_map import bind
from stage_coverage import Source,evaluate,unpack
from request_audit import hash_value
from coverage_export import export
from safety_check import risk_scan,css_probe,sync_playwright
from regression_compare import snapshot,compare


def verify_html(path,sim):
    with sync_playwright() as pw:
        opt={} if Path(pw.chromium.executable_path).is_file() else {"channel":"chrome"}
        br=pw.chromium.launch(**opt,headless=True,args=['--disable-background-networking'])
        tab=br.new_page(offline=True,viewport={"width":1440,"height":920})
        tab.set_default_timeout(4500)
        errors=[]
        tab.on("pageerror",lambda err:errors.append(str(err)[:120]))
        tab.on("request",lambda req:errors.append("remote") if not req.url.startswith(('data:','file:')) else None)
        tab.goto(path.resolve().as_uri())
        q=tab.locator
        check(not errors,"initial viewer error "+str(errors))
        check(q("[data-sim]").count()==(9 if sim else 1),"candidate view missing")
        for btn in q('[data-sim]').all():
            btn.click()
            check(q('#coverage h2').count()==1,'switch failed')
        q('[data-mode-key=stats]').click()
        for n in range(1,10):
            q('#coverage select').select_option(str(n))
            check(q('#coverage tr').count()>10,'missing page stats')
        q('#coverage select').select_option('0')
        q('[data-mode-key=issues]').click()
        check(q('#coverage .locate').count()>0,'source links')
        if sim:
            q('[data-sim=B]').click()
            q('#coverage details').first.locator("summary").click()
            check('4096' in q('#coverage details').first.inner_text(),'missing title tail')
            q('#coverage .locate').first.click()
            check(q('#pageNum').inner_text().startswith("5"),'source jump failed')
            q('#openCompare').click()
        q('[data-mode-key=gaps]').click()
        q('#coverage .strip button').last.click()
        check(q('#probe[open]').count()==1 and not errors,'reference navigation')
        br.close()
        return dict(status="PASS",cases=9 if sim else 1,pages=9,errors=errors,remote=0)


def render(dest,prior,reference,ledger,comparisons,stats,records):
    def simple(b):return {k:b[k] for k in ('id','text','paragraphs','ranges')}
    body=(prior/"index.html").read_text('utf8')
    check(body.count('</html>')==1,'unexpected base html')
    comparisons[0].update(code="live",mock=False,results={},problems=ledger['issues'],
        tasks=[simple(x) for x in ledger["blocks"] if x['accepted']])
    obj=dict(base=[simple(x) for x in reference["blocks"] if x['accepted']],stats=stats,
        live={o['id']:o['translated'] for o in records},reports=comparisons)
    data=json.dumps(obj,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    js=(HERE/'templates/coverage.js').read_text("utf8")
    with (dest/"index.html").open("x",encoding='utf8') as f:
        f.write(body.replace('</html>','<script id="coverage-data" type="application/json">'+data+'</script><script>'+js+'</script></html>'))


def actual_source():
    return {p.relative_to(REPO).as_posix():sha(p) for p in sorted((FRONT/'src').rglob('*'))
            if p.is_file() and p.suffix in ('.tsx','.ts','.css')}


def retrieve(ident,build):
    root,stamp=rm.paths(R3,ident)
    check(rm.validate(R3,ident,build)['status']=="PASS","invalid parent")
    return root,sha(stamp),read(root/'expected.json')


def execute(mode,baseline,pdf,build,capture=None):
    strict=mode=='history'
    check(bool(capture)==strict,'only history requires --capture')
    prior,seal,prev=retrieve(baseline,build)
    reference,oldseal,olddata=retrieve(prev["parent_run"],build)
    check(olddata['source_batch']=='live' and olddata["version"]==prev["version"] and
          seal and oldseal==prev['parent_seal'] and prev["pdf_sha256"]==sha(pdf)==olddata["pdf_sha256"],
          'foreign reference or PDF')
    check(all((prior/k).exists() for k in ['metadata.json','view-check.json','index.html']),'reference is not a probe')
    base=R3/'baseline/alexnet'
    ann=R3/'baseline'/prev["version"]/'annotations'
    src=Source(ann,base)
    numbers=prev["pages"]
    check(src.fingerprint==prev["pdf_sha256"],"PDF baseline")
    if strict:
        current,capseal,cap=retrieve(capture,build)
        check(cap['input_sha256']==prev['input_sha256'] and cap['parent_run']==prev['parent_run']
              and cap["version"]==prev["version"] and cap["pages"]==numbers,"not same reference")
        check(not subprocess.check_output(["git","diff","archive-r2-20261213","--","academic-translator"]),"strict production drift")
        check(cap["environment"]["scripts"]["probe_map.py"]==sha(HERE/'probe_map.py') and
              cap['environment']['scripts']['request_audit.py']==sha(HERE/'request_audit.py'),"stale payload checker")
    env=rm.environment()
    production=actual_source()
    ident="R3-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+env["commit"][:8]+"-"+secrets.token_hex(4)
    files=["index.html","view.json","history.json","unions.json","requests.json","problems.json","stages.csv",
           "paragraphs.csv","retained.csv","safety.json","space.csv","snapshot.json","comparison.json","summary.json",
           "capture.json","block-safety.csv"]
    if strict:files+=["fixtures.json","simulations.json","cases.csv"]
    else:files+=[f"page-{n}.json" for n in numbers]
    required={f"runs/{ident}/{f}":ident for f in files}
    required.update({k:prev["required"][k] for k in prev['input_sha256']})
    common=dict(mode="offline-baseline",build=prev['build'],pdf_sha256=src.fingerprint,version=src.version)
    items=["inputs","source-to-request","separate-historical-join","coverage","safety","compare","viewer"]
    if strict:items+=["strict-reproduction","injections","simulated-A-H"]
    dest=rm.start(R3,ident,dict(**common,scope="T1.4B",comparisonMode=mode,referenceRun=baseline,
        referenceSeal=seal,strictCapture=capture,captureSeal=capseal if strict else None,baseline="baseline",
        imports=prev['imports'],required=required,pages=numbers,items=items,environment=env,
        referenceBuildOnly=True,sourceTree=production,sourceSha256=hash_value(production)))
    print(ident,flush=True)
    try:
        settings=read(prior/"metadata.json")
        ratio=settings["scale"]*settings["dpr"]
        scenes=[read(prior/f'page-{n}.json') for n in numbers]
        events=read(reference/'events.jsonl')
        before=evaluate(src,scenes)
        check(not before["errors"],'invalid baseline payloads')
        preSafety=risk_scan(src,scenes,pdf,base,ratio)
        ref=snapshot(src,scenes,before,baseline,preSafety)
        if strict:
            now=[read(current/f'page-{n}.json') for n in numbers]
            meta=read(current/"metadata.json")
            for d in now:
                check(d["run"]==capture and d['pdf']==src.fingerprint,'wrong capture')
                bind(d,read(base/'historical/live'/f'live-{d["page"]}.json'),events,src.ref,ratio)
        else:
            meta,now=replay(pdf,numbers,settings['scale'],settings["dpr"])
            for d in now:
                for z in d['nodes']:
                    z["outcome"]="accepted" if z["accepted"] else "rejected"
                save(dest/f'page-{d["page"]}.json',dict(**d,run=ident,pdf=src.fingerprint))
        save(dest/'capture.json',dict(adapter=meta,mode=mode,scriptBuild=hash_value(meta['modules']),
             actualSource=hash_value(production),transport="simulation only",run=ident))
        actual=evaluate(src,now)
        safety=risk_scan(src,now,pdf,base,ratio)
        css=css_probe(now)
        save(dest/'safety.json',safety)
        csv_file(dest/'block-safety.csv',[dict(page=z['page'],id=z['id'],accepted=z['accepted'],risk=z['risk'],
             neighbors=z['neighbors'],protected=z["protected"],real_readability=z["actualReadability"]) for z in safety])
        csv_file(dest/'space.csv',[dict(page=z['page'],id=z['id'],test=z['test'],overflow=z['overflow'],
             height=z['height'],uncut=z['uncut'],uncutOverlap=z["uncutOverlap"],button=z.get('button'),
             buttonOverlap=z["buttonOverlap"],gutter=z.get("gutter")) for z in css])
        new=snapshot(src,now,actual,ident,safety)
        save(dest/'snapshot.json',new)
        diff=compare(src,ref,new)
        save(dest/'comparison.json',diff)
        stats,ps,records=export(dest,src,actual,events,now,ident,prev["parent_run"])
        sims=[]
        if strict:
            check(not diff['changes'] and len(ps)==65 and len(src.main)==24507 and
                  len(actual["data"]["body"])==22044 and len(actual["requests"])==68,"strict totals")
            sys.path.insert(0,str(HERE/'tests'))
            from test_coverage import fixtures,experiments
            cases=fixtures(src,scenes,base,prior)
            save(dest/'fixtures.json',cases)
            sims=experiments(src,scenes,ref,base,pdf,ratio)
            save(dest/'simulations.json',sims)
            csv_file(dest/'cases.csv',[dict(case=t['code'],status=t['status'],before=t['before'],after=t['after'],
                new=len(unpack(t['recovered'])),lost=len(unpack(t["lost"])),flags=sorted({x['kind'] for x in t['changes']}),
                candidates=t['tasksAfter'],edges=t['edgesAfter']) for t in sims])
        render(dest,prior,ref,actual,[diff]+sims,stats,records)
        save(dest/'view.json',verify_html(dest/'index.html',strict))
        save(dest/'summary.json',dict(run=ident,comparisonMode=mode,decision=diff["status"],requests=len(actual['requests']),
            validPayloads=not actual["errors"],counts={k:len(actual['data'][k]) for k in ['extracted','candidate',
            'accepted','body','placeholder','duplicate','invalid']},stages=[s for s in stats if s["页"]=="全篇"],
            simulated=len(sims),tests=len(cases) if strict else None,readability=None,translationQuality=None))
        check(not actual['errors'],'invalid captured requests; see requests.json')
        evidence=[]
        for k,batch in required.items():
            h=sha(rm.within(R3,k))
            check(k not in prev['input_sha256'] or prev['input_sha256'][k]==h,'baseline modified')
            evidence.append(dict(path=k,run_id=ident,batch=batch,sha256=h))
        check(actual_source()==production and env['scripts']==rm.environment()['scripts'] and sha(pdf)==src.fingerprint,'changed input')
        check(retrieve(baseline,build)[1]==seal and retrieve(prev["parent_run"],build)[1]==oldseal,'parent changed')
        if strict:check(retrieve(capture,build)[1]==capseal,"capture changed")
    except Exception as exc:
        rm.finish(R3,ident,dict(**common,status="FAIL",reason=rm.reason(exc),engine=None,completed=[],pages=[],evidence=[]))
        raise
    rm.finish(R3,ident,dict(**common,status="PASS",reason=None,engine=None,completed=items,pages=numbers,evidence=evidence))
    print(rm.validate(R3,ident,build))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=['history','regression'],required=True)
    cli.add_argument("--baseline",required=True)
    cli.add_argument("--capture")
    cli.add_argument("--build",type=Path,required=True)
    cli.add_argument("--pdf",type=Path,required=True)
    execute(**vars(cli.parse_args()))

