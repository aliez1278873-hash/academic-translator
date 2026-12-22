"""Publish a revision next to its immutable parent. The source ledger stays in the parent."""
import argparse
import re
import tempfile
from pathlib import Path

from baseline import read, csv_file, outputs
from consistency import fact_spans, check
from pdf_source import digest, save
from validate_source import validate, index, expand


def publish(base, rules_file, dest):
    old = base/"annotations"
    parent = validate(base)
    rules, spec = read(rules_file), read(old/"editorial.json")
    check(not dest.exists() and base.resolve()!=dest.resolve(), "revision exists")
    check(digest(old/"baseline.json")==rules["parent_sha256"], "unapproved parent")
    check(spec["version"]!=rules["version"],"reuse of version")
    pattern=re.compile(r"\b"+re.escape(rules["term"])+r"\b", re.I)
    term_rows=[]
    masks=index(read(old/"normalization.jsonl"))
    for x in read(old/"regions.jsonl"):
        if not x["translate"]:
            continue
        for hit in pattern.finditer(x["text"]):
            m=masks[x["id"]]
            span=set(range(*hit.span()))
            check(span<=expand(m["main_ranges"]) and not span & expand(m["language_ranges"]), "term mask")
            term_rows.append(dict(region=x["id"],page=x["page"],paragraph=x["paragraph"],
                word=hit.group(),start=hit.start(),end=hit.end(),main=len(span),language=0))
    check(len(term_rows)==rules["term_expected"], "unreviewed term count")
    check(list(dict.fromkeys(x["region"] for x in term_rows))==
          rules["decisions"][rules["term_decision"]]["regions"], "missing term links")
    spec["version"]=rules["version"]
    for change in rules.get("formula_corrections",[]):
        values=spec["formula"][change["region"][1:]]
        check(values[change["index"]]==change["before"],"unexpected formula context")
        values[change["index"]]=change["after"]
    for q in spec["review"]:
        q[1]=rules["decisions"][q[0]]["regions"]
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/"revision"
        stage.mkdir()
        out=stage/"annotations"
        stats=outputs(base,spec,out)
        save(out/"decisions.json",rules)
        csv_file(out/"terms.csv",term_rows)
        save(out/"cid.json", [dict(v,source_image="source/p%d.png"%v["page"],
            transcription_verified=False) for v in parent["cid_pending"]])
        regions=index(read(out/"regions.jsonl"))
        facts=read(out/"facts.jsonl")
        for row in facts:
            k=row["region"]
            row["spans"]=fact_spans(regions[k],masks[k],rules["anchors"][row["id"]]["values"])
        reviews=read(out/"review.json")
        for q in reviews:
            q.update(status="口径已确认",recommendation=rules["decisions"][q["id"]]["decision"])
        # Recreate only unsealed products in the private staging directory.
        for key, items, ext in (("facts",facts,"jsonl"),("review",reviews,"json")):
            for suffix in (ext,"csv"):
                (out/(key+"."+suffix)).unlink()
            save(out/(key+"."+ext),items)
            csv_file(out/(key+".csv"),items)
        files={k:h for k,h in read(old/"baseline.json")["files"].items() if k.startswith("source/")}
        files.update({"annotations/"+f.name:digest(f) for f in sorted(out.iterdir())})
        save(out/"baseline.json",dict(version=spec["version"],pdf_sha256=spec["pdf_sha256"],
            parent_sha256=rules["parent_sha256"],source_only=True,source_root=base.name,
            status="口径已确认，原文修订版冻结",files=files,scope="区域原审查标记保留，不代表人工全文通过"))
        verified=validate(base,out)
        check(verified["cid_pending"]==parent["cid_pending"],"CID provenance")
        delta={k:[read(old/"statistics.json")[k],stats[k]] for k in ("main","language","paragraphs","cross")}
        save(stage/"verification.json",dict(delta=delta,checks=verified,
             revision_sha256=digest(out/"baseline.json"),parent_sha256=rules["parent_sha256"]))
        stage.rename(dest)
        return delta


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ["base","rules","dest"]:
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    print(publish(args.base,args.rules,args.dest))
