"""Run the independent source/route audit. Never requests translations or starts the app."""
import argparse
from collections import Counter
from datetime import datetime
from pathlib import Path
import secrets
import sys
import subprocess
import tempfile

import run_manager as rm
from baseline import read
from consistency import check
from pdf_source import digest
from trace_export import export
from trace_source import trace
from validate_source import validate

sys.path.insert(0,str(rm.HERE/"tests"))
import test_consistency
from test_trace import exercise, revision_probes
from check_trace_view import inspect_view


def audit(args):
    base, dest, pre = [p.resolve() for p in (args.base,args.revision,args.precheck)]
    ann=dest/"annotations"
    frozen=read(ann/"baseline.json")
    prior=rm.audit(rm.R3,args.parent_run,args.build)
    check(prior["status"]=="PASS","source run must pass")
    check(frozen["pdf_sha256"]==digest(args.pdf)==prior["pdf_sha256"],"original PDF identity")
    check(frozen["version"]==args.version and base.name==frozen["source_root"],"revision mismatch")
    expected_old=read(rm.R3/"runs"/args.parent_run/"expected.json")
    check(expected_old["input_sha256"]["annotations/baseline.json"]==frozen["parent_sha256"] and
          expected_old["input_sha256"]["manifest.json"]==digest(base/"manifest.json"),"unbound candidate")
    check(digest(pre/"previous_validator.py")==expected_old["environment"]["scripts"]["validate_source.py"],
          "precheck differs from previous validator")
    env=rm.environment()
    build=rm.verify_build(args.build)
    ident="R3-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+env["commit"][:8]+"-"+secrets.token_hex(4)
    prefix=f"runs/{ident}/"
    batch=args.batch
    files,required={},{}
    def bind(path,group,checksum=None):
        rel=path.relative_to(rm.R3).as_posix()
        check(rel.startswith("baseline/") and path.is_file(),"invalid input")
        actual=digest(path)
        if checksum:
            check(actual==checksum,"wrong source artifact "+rel)
        required[rel]=group
        files[rel]=actual
    parent_name=prior["version"]
    bind(base/"manifest.json","archive-index")
    bind(base/"annotations/baseline.json",parent_name)
    for k,h in read(base/"annotations/baseline.json")["files"].items():
        bind(rm.within(base,k),parent_name,h)
    for name in ["rules-v1.2.json","previous_validator.py","before.json","after.json"]:
        bind(pre/name,"isolated-precheck")
    check(read(pre/"rules-v1.2.json")==read(ann/"decisions.json"),"decisions mismatch")
    bind(ann/"baseline.json",args.version)
    bind(dest/"verification.json",args.version)
    check(read(dest/"verification.json")["revision_sha256"]==digest(ann/"baseline.json"),"revision checksum")
    for k,h in frozen["files"].items():
        if k.startswith("annotations/"):
            bind(rm.within(dest,k),args.version,h)
    for row in read(base/"manifest.json")["files"]:
        if row["source_batch"]==batch:
            bind(rm.within(base,row["path"]),batch,row["sha256"])
    pages=[p["page"] for p in read(base/"source/document.json")["pages"]]
    check(pages==prior["pages"] and args.pilot in pages, "incorrect page roster")
    products=["checks.json","injection.json","pilot.json","events.jsonl","paragraphs.jsonl",
              "paragraphs.csv","regions.jsonl","findings.csv","collisions.csv","stages.csv",
              "protection.csv","tasks.csv","pages.csv","summary.json","index.html","view-check.json",
              "preview.png"]+[f"page-{p}.json" for p in pages]
    imports=sorted(set(required.values()))
    required.update({prefix+k:ident for k in products})
    identity=dict(build=build,pdf_sha256=frozen["pdf_sha256"],version=args.version,mode="offline-baseline")
    cases=["revision","consistency-faults","route-fixtures","pilot","all-pages","ledger","browser","hashes"]
    plan=dict(identity,environment=env,baseline="baseline",parent_run=args.parent_run,pages=pages,items=cases,
              required=required,imports=imports,source_batch=batch,input_sha256=files,pilot=args.pilot,
              scope="T1.2.1 and T1.3 only, no model invocation")
    run=rm.start(rm.R3,ident,plan)
    result=dict(identity,status="PASS",reason=None,engine=None,source_batch=batch,completed=[],pages=[],evidence=[])
    done=result["completed"]
    try:
        verified=validate(base,ann)
        rm.save(run/"checks.json",verified)
        done.append("revision")
        before=read(pre/"before.json")
        after=test_consistency.exercise(base,test_consistency.validate_source)
        check(before["validator"]==digest(pre/"previous_validator.py"),"old validator identity")
        check([(r["test"],r["updated_sha256"]) for r in before["cases"]]==
              [(r["test"],r["updated_sha256"]) for r in after["cases"]],"fault fixtures differ")
        probes=revision_probes(base,ann)
        fixtures=exercise()
        rm.save(run/"injection.json",dict(before=before,after=after,revised=probes,trace=fixtures))
        check(after["total"]==after["rejected"] and all(x["pass"] for x in probes),"faults not detected")
        done.append("consistency-faults")
        check(fixtures and all(row["pass"] for row in fixtures),"trace fixture failure")
        done.append("route-fixtures")
        pilot=trace(base,ann,[args.pilot],batch)
        rm.save(run/"pilot.json",dict(page=args.pilot,batch=batch,regions=pilot[0],events=pilot[1],paragraphs=pilot[2]))
        done.append("pilot")
        rows,events,ps=trace(base,ann,pages,batch)
        check(pilot[1]==[e for e in events if e["page"]==args.pilot],"pilot mapping changed")
        check(len(ps)==verified["logical_paragraphs"] and all(e["matches"] for e in events),"unmatched records")
        check(all(len(p["regions"]) and p["main"]==p["task"]+p["unknown"]+p["excluded"] for p in ps),
              "unbalanced paragraph")
        audit_calls=read(base/f"historical/{batch}/{batch}-calls.json")
        check(Counter(row["row"] for e in events for row in e["calls"])==Counter(range(1,len(audit_calls)+1)),
              "unmatched or multiply attributed request")
        done.append("all-pages")
        total=export(run,base,ann,rows,events,ps,batch,ident)
        check(total["main"]==verified["main"]==sum(p["main"] for p in ps),"main denominator")
        for k in ["task","unknown","excluded","duplicate","displayed","failed"]:
            check(total[k]==sum(p[k] for p in ps),k+" aggregate mismatch")
        done.append("ledger")
        rm.save(run/"view-check.json",inspect_view(run/"index.html",run/"preview.png"))
        done.append("browser")
        for rel,group in required.items():
            checksum=digest(rm.within(rm.R3,rel))
            check(rel not in files or files[rel]==checksum,"changed input "+rel)
            result["evidence"].append(dict(path=rel,run_id=ident,batch=group,sha256=checksum))
        check(env["scripts"]==rm.environment()["scripts"],"scripts changed during observation")
        done.append("hashes")
        result["pages"]=pages
    except Exception as exc:
        result.update(status="INCOMPLETE" if isinstance(exc,FileNotFoundError) else "FAIL",
                      reason=rm.reason(exc))
    rm.finish(rm.R3,ident,result)
    return rm.audit(rm.R3,ident,args.build)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ["base","revision","precheck","build","pdf"]:
        parser.add_argument("--"+k,type=Path,required=True)
    parser.add_argument("--version",required=True)
    parser.add_argument("--parent-run",required=True)
    parser.add_argument("--batch",choices=["live"],required=True)
    parser.add_argument("--pilot",type=int,required=True)
    record=audit(parser.parse_args())
    print(record)
    sys.exit(0 if record["status"]=="PASS" else 2)
