"""Write a single trace run's two-way source index, stage counts and local viewer."""
from collections import Counter
from baseline import bounds, csv_file, read
from review_html import render
from validate_source import index, expand
from trace_source import COLORS
from pdf_source import save

STAGES=["独立基准","PDF 提取","原始行","分类","阅读顺序","段落合并","保护","碰撞",
        "accepted","任务生成","请求返回","显示块"]


def export(dest,base,ann,rows,events,ps,batch,ident):
    maps=index(read(ann/"normalization.jsonl"))
    lines=index(read(ann/"lines.jsonl"))
    glyph=index(read(base/"source/glyphs.jsonl"))
    regions=index(read(ann/"regions.jsonl"))
    by_event=index(events)
    version=read(ann/"baseline.json")["version"]
    stages=[]
    questions=[]
    for d in rows:
        k=d["id"]
        m=maps[k]
        d["overlays"]=[]
        for kind,color in (("unknown","blue"),("excluded","red")):
            affected=set()
            for i in expand(d["ranges"][kind]):
                affected.update(range(*m["to_raw"][i]))
            if not affected:
                continue
            for lid,start,_ in m["line_offsets"]:
                boxes=[g["box"] for g in (glyph[i] for i in lines[lid]["glyphs"])
                       if any(start+j in affected for j in range(*g["range"]))]
                if boxes:
                    d["overlays"].append(dict(color=color,line=lid,box=bounds(boxes)))
        d["baseline"]=version
        d["source_objects"]=regions[k]["objects"]
        d["tasks"]=[i for i in d["events"] if by_event[i]["kind"]=="segment"]
        d["displays"]=[i for i in d["tasks"] if by_event[i]["snapshot"]]
        d["issues"]=[i for i in d["events"] if by_event[i]["kind"]=="issue"]
        d["confidence"]={i:by_event[i]["confidence"] for i in d["events"]}
        d["evidence"]=[by_event[i]["evidence"] for i in d["events"]]
        stages.append(dict(id=k,page=d["page"],paragraph=d["paragraph"],type=d["role"],
                           batch=batch,**dict(zip(STAGES,d["stages"].values()))))
        def finding(cls,reason,chars,spans,ids):
            questions.append(dict(page=d["page"],region=k,paragraph=d["paragraph"],batch=batch,
                    category=cls,reason=reason,characters=chars,ranges=spans,evidence=ids))
        if d["counts"]["excluded"]:
            finding("已证实排除","erase-overlap",d["counts"]["excluded"],d["ranges"]["excluded"],d["issues"])
        for gap in d["gaps"]:
            finding("快照疑似遗漏，具体阶段缺证",gap["text"],len("".join(gap["text"].split())),
                    [gap["normalized"]],gap["lines"])
        if d["counts"]["failed"]:
            finding("任务有记录，显示无译文","请求失败或拦截",d["counts"]["failed"],
                    d["ranges"]["failed"],d["tasks"])
        for note in d["flags"]:
            finding("需复核",note,"","",d["events"])
    save(dest/"events.jsonl",events)
    save(dest/"regions.jsonl",rows)
    save(dest/"paragraphs.jsonl",ps)
    csv_file(dest/"paragraphs.csv",ps)
    csv_file(dest/"stages.csv",stages)
    csv_file(dest/"findings.csv",questions)
    csv_file(dest/"protection.csv",[dict(id=x["id"],type=x["type"],page=x["page"],parent=x.get("parent"),
             paragraph=x["paragraph"],text=x["text"],reason=x["reason"],production="保护执行与保真未验证")
             for x in regions.values() if x["protect"]])
    csv_file(dest/"tasks.csv",[dict(id=e["id"],page=e["page"],batch=batch,role=e["role"],
        source=e["text"],targets=list(dict.fromkeys(m["paragraph"] for m in e["matches"])),
        regions=[m["region"] for m in e["matches"]],calls=e["calls"],snapshot=e["snapshot"],
        full=e["full"],fail=e["fail"],confidence=e["confidence"],evidence=e["evidence"])
        for e in events if e["kind"]=="segment"])
    csv_file(dest/"collisions.csv",[dict(id=e["id"],page=e["page"],batch=batch,reason=e["reason"],
        paragraphs=list(dict.fromkeys(m["paragraph"] for m in e["matches"])),
        regions=[m["region"] for m in e["matches"]],source=e["text"],box=e["box"],
        obstacle=e.get("obstacle"),overlap=e.get("overlap"),coincident_boxes=e.get("same_box"),
        nearby_lines=e.get("nearby"),evidence=e["evidence"]) for e in events if e["kind"]=="issue"])
    totals=[]
    for n in range(1,len(read(base/"source/document.json")["pages"])+1):
        rr=[x for x in rows if x["page"]==n]
        ee=[e for e in events if e["page"]==n]
        page=dict(page=n,main=sum(r["main"] for r in rr),
                  **{k:sum(r["counts"][k] for r in rr) for k in rr[0]["counts"]},
                  segments=sum(e["kind"]=="segment" for e in ee),issues=sum(e["kind"]=="issue" for e in ee))
        totals.append(page)
        save(dest/f"page-{n}.json",dict(run_id=ident,batch=batch,version=version,summary=page,
             source=f"historical/{batch}/{batch}-{n}.json",regions=rr,events=ee))
    total={key:sum(p[key] for p in totals) for key in totals[0] if key!="page"}
    csv_file(dest/"pages.csv",totals+[dict(page="总计",**total)])
    save(dest/"summary.json",dict(run_id=ident,source_batch=batch,version=version,totals=total,
             paragraphs=dict(Counter(p["state"] for p in ps)),quality_verdict=None))
    html=render(base,ann,dict(rows=rows,events=events,batch=batch,run_id=ident,version=version,
                              echoes={p["id"]:p["echoes"] for p in ps if p["echoes"]},
                              stages=STAGES,legend=COLORS))
    with (dest/"index.html").open("xb") as f:
        f.write(html)
    return total
