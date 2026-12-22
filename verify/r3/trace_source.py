"""Offline evidence join. Only one named collection is admitted per run."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import hashlib
import re
import unicodedata as ud

from baseline import read, bounds
from consistency import check
from pdf_source import digest
from validate_source import index, expand

COLORS = dict(green="任务有证据", yellow="部分处理或疑点", red="排除或快照缺失",
              gray="基准保护", blue="证据不足")


def intervals(indices):
    result = []
    for i in sorted(set(indices)):
        if result and result[-1][1]==i:
            result[-1][1]+=1
        else:
            result.append([i,i+1])
    return result


def rect(x):
    return [x["x"], x["y"], x["x"]+x["w"], x["y"]+x["h"]]


def intersect(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0])), max(0,min(a[3],b[3])-max(a[1],b[1]))


def in_box(box, xy):
    x,y=xy
    return box[0]<=x<box[2] and box[1]<=y<box[3]


def canonical(c):
    return ud.normalize("NFKC",c).translate(str.maketrans({"’":"'","‘":"'","“":'"',"”":'"',"‐":"-","−":"-"}))


def sources(ann, base):
    regions=index(read(ann/"regions.jsonl"))
    maps=index(read(ann/"normalization.jsonl"))
    glyph=index(read(base/"source/glyphs.jsonl"))
    lines=index(read(base/"source/lines.jsonl"))
    corrections=read(ann/"editorial.json").get("corrections",{})
    for rid, m in maps.items():
        r=regions[rid]
        r["main_ranges"]=m["main_ranges"]
        r["corrections"]=corrections
        r["inline"]=[regions[x]["range"] for x in r["objects"] if regions[x]["type"]=="行内公式"]
        r["points"]={}
        positions={}
        for lid,start,_ in m["line_offsets"]:
            for gid in lines[lid]["glyphs"]:
                g=glyph[gid]
                for k in range(*g["range"]):
                    positions[k+start]=g
        for i, (lo,hi) in enumerate(m["to_raw"]):
            objects=[positions[n] for n in range(lo,hi) if n in positions]
            if not objects or m["normalized"][i].isspace():
                continue
            x,y,u,v=bounds([g["box"] for g in objects])
            r["points"][i]=((x+u)/2,(y+v)/2)
        check(expand(m["main_ranges"])<=r["points"].keys(),rid+" unlocated main character")
    return regions,maps


def projection(text, labels, corrections):
    # The stored request uses placeholders. Labels come from this same block only.
    result, positions=[],[]
    patterns=[r"\s*".join(map(re.escape,k)) for k in corrections]
    for m in re.finditer("|".join([r"\[\[F(\d+)\]\]",*patterns,"."]),text,re.S):
        token=m[0]
        token=corrections.get("".join(token.split()),token)
        if m[1] is not None:
            i=int(m[1])
            token=labels[i] if i<len(labels) else "\ufffc"
        for c in canonical(token):
            if not c.isspace():
                result.append(c)
                positions.append([*m.span()])
    return "".join(result),positions


def align(regions, box, text, labels=()):
    """Use glyph centers as a hard spatial constraint before comparing ordered text."""
    ref,keys=[],[]
    anonymous=not labels and "[[F" in text
    for r in regions:
        if not r["translate"]:
            continue
        for i,pt in r["points"].items():
            if in_box(box,pt):
                if anonymous and any(a<=i<b for a,b in r.get("inline",())):
                    continue
                for c in canonical(r["text"][i]):
                    ref.append(c)
                    keys.append((r["id"],i))
    query,pos=projection(text,labels,regions[0].get("corrections",{}) if regions else {})
    reference="".join(ref)
    if not reference or not query:
        return {}, [], "无可靠对应"
    # A large ambiguous rectangle cannot disambiguate identical passages.
    if reference.count(query)>1 and len(query)>1:
        return {}, [], "多重匹配待查"
    if reference!=query and "-\n" in text:
        keep=[i for i,(a,b) in enumerate(pos) if text[a:a+2]!="-\n"]
        if "".join(query[i] for i in keep)==reference:
            query, pos=reference,[pos[i] for i in keep]
    matches=SequenceMatcher(None,reference,query,autojunk=False).get_matching_blocks()
    assigned=defaultdict(set)
    pieces=[]
    for i,j,size in matches:
        if not size or (size<4 and size<min(len(query),len(ref)) and
                        not (i+size==len(ref) and j+size==len(query) and pieces)):
            continue
        if size==min(len(query),len(ref)) and size<4 and query!=reference:
            continue
        run=None
        for step in range(size):
            rid,k=keys[i+step]
            a,b=pos[j+step]
            assigned[rid].add(k)
            if not run or run["region"]!=rid or k>run["end"]+1:
                run=dict(region=rid,start=k,end=k+1,producer=[a,b])
                pieces.append(run)
            run["end"]=k+1
            run["producer"][1]=b
    # Drop isolated common fragments. They are not evidence of a match.
    if sum(map(len,assigned.values())) < .70*max(len(reference),len(query)):
        return {}, [], "无可靠对应"
    return dict(assigned),pieces,("字形位置及全文一致" if query==reference else "局部逐字及位置一致，差异待核")


def callkey(text):
    return len(text.encode('utf-16-le'))//2,hashlib.sha256(text[:35].encode("utf8")).hexdigest()


def records(base,batch,pages):
    inventory=read(base/"manifest.json")
    folder="historical/"+batch+"/"
    roster={x["path"]:x for x in inventory["files"] if x["source_batch"]==batch}
    def get(name):
        path=folder+batch+"-"+name+".json"
        check(path in roster and digest(base/path)==roster[path]["sha256"],"missing or foreign "+path)
        return read(base/path)
    calls=get("calls")
    buckets=defaultdict(list)
    for i,c in enumerate(calls,1):
        buckets[(c["len"],c["head_sha256"])].append(dict(row=i,status=c.get("status"),code=c.get("code"),
            blocked=bool(c.get("blocked")),engine=c.get("engine"),model=c.get("model"),cached=c.get("cached")))
    docs={n:get(str(n)) for n in pages}
    check(all(n==d["page"] for n,d in docs.items()),"wrong page")
    keys=Counter(callkey(s["block"]["text"]) for d in docs.values() for s in d["segments"])
    for n,doc in docs.items():
        detail=index(doc["details"])
        ids=set()
        for i,s in enumerate(doc["segments"]):
            b=s["block"]
            check(b["id"] in detail and b["id"] not in ids, "segment identity")
            ids.add(b["id"])
            signature=callkey(b["text"])
            candidates=buckets.get(signature,[])
            links=candidates if keys[signature]==1 else []
            yield dict(batch=batch,page=n,id=b["id"],kind="segment",text=b["text"],role=b["role"],
                       labels=[f["label"] for f in b["formulas"]],box=rect(b),calls=links,
                       ambiguous_calls=[] if links else candidates,
                       evidence=f"{folder}{batch}-{n}.json#/segments/{i}",snapshot=s["display"]["text"],
                       full=s.get("fullText"),fail=detail[b["id"]]["fail"],folded=s["display"]["folded"],
                       request_key=list(signature),call_source=folder+batch+"-calls.json")
        for i,z in enumerate(doc["issues"]):
            item=dict(batch=batch,page=n,id=f"p{n}-issue-{i+1:02}",kind="issue",role=None,text=z["text"],
                      evidence=f"{folder}{batch}-{n}.json#/issues/{i}",box=rect(z["region"]),labels=[],
                      reason=z["kind"],calls=[])
            if z.get("obstacle"):
                item["obstacle"]=rect(z["obstacle"])
                item["overlap"]=list(intersect(item["box"],item["obstacle"]))
            yield item


def match_page(regions, records, batch):
    results=[]
    for ev in records:
        check(ev["batch"]==batch, "foreign evidence batch")
        local=[r for r in regions if r["page"]==ev["page"]]
        hits,pieces,confidence=align(local,ev["box"],ev["text"],ev["labels"])
        ev.update(matches=[],alignment=pieces,confidence=confidence)
        for r in local:
            rid=r["id"]
            if rid not in hits:
                continue
            main=hits[rid]&expand(r["main_ranges"])
            if not main:
                continue
            ev["matches"].append(dict(region=rid,paragraph=r["paragraph"],offsets=intervals(main)))
        ev["merged"]=len({x["paragraph"] for x in ev["matches"]})>1
        ev["confidence_basis"]="同页字形中心落框 + 有序规范文本等值片段。未匹配字符不归因。"
        if "obstacle" in ev:
            ob=ev["obstacle"]
            ev["nearby"]=[dict(region=r["id"],line=lid,box=box)
                for r in local for lid,box in zip(r["lines"],r["boxes"])
                if all(abs(x-y)<1.6 for x,y in zip(ob,box))]
            ev["same_box"]=[z["id"] for z in records if z is not ev and z["page"]==ev["page"]
                            and all(abs(x-y)<.01 for x,y in zip(z["box"],ob))]
        results.append(ev)
    return results


def chunks(mask, r, mapping):
    # Here the main mask omits spaces and protected objects. Only bridge whitespace.
    spans=[]
    for k in sorted(mask):
        if spans and (k==spans[-1][1] or r["text"][spans[-1][1]:k].isspace()):
            spans[-1][1]=k+1
        else:
            spans.append([k,k+1])
    out=[]
    for lo,hi in spans:
        x,y=mapping["to_raw"][lo][0],mapping["to_raw"][hi-1][1]
        out.append(dict(normalized=[lo,hi],raw=[x,y],text=r["text"][lo:hi],
                        lines=[lid for lid,a,b in mapping["line_offsets"] if x<b and y>a]))
    return out


def summarize(regions,maps,events,batch):
    index(events)
    out=[]
    for r in regions:
        k=r["id"]
        main=expand(r["main_ranges"])
        references=[(ev,expand(m["offsets"])) for ev in events for m in ev["matches"] if m["region"]==k]
        task,issue,seen,failure,notes=[],[],[],[],[]
        for ev,indices in references:
            if ev["kind"]=="issue":
                if ev["reason"]=="erase-overlap":
                    issue.extend(indices)
                continue
            if ev["calls"] or ev["snapshot"] or ev["fail"]:
                task.extend(indices)
            if ev["snapshot"]:
                seen.extend(indices)
            if ev["fail"]:
                failure.extend(indices)
            role={"主标题":"heading","章节标题":"heading","图表题注":"caption","解释性脚注":"footnote"}.get(r["type"],"body")
            if ev["role"]!=role:
                notes.append(ev["id"]+" 类型不符 "+ev["role"])
            if ev["merged"]:
                notes.append("疑似跨段合并")
            if not ev["calls"]:
                notes.append("请求身份缺证")
            if ev["confidence"].startswith("局部"):
                notes.append("局部字形差异")
        unknown=main-set(task)-set(issue)
        dup={i for i,n in Counter(task).items() if n>1}
        if dup:
            notes.append("重复映射")
        if set(task)&set(issue):
            notes.append("已排除候选与任务范围交叠")
        if len([e for e,_ in references if e["kind"]=="segment"])>1:
            notes.append("同区多块，需核对分段")
        if failure:
            notes.append("请求失败或被拦截")
        masks=dict(task=set(task),excluded=set(issue)-set(task),unknown=unknown,duplicate=dup,
                   displayed=set(seen),failed=set(failure))
        excluded=masks["excluded"]
        check(all(s<=main for s in masks.values()) and len(masks["task"])+len(excluded)+len(unknown)==len(main),
              "range partition "+k)
        color=("gray" if not r["translate"] else "red" if excluded and not task else
               "blue" if not task else "yellow" if notes or unknown or excluded else "green")
        stages=dict(independent="已标注",extraction="原始日志缺证",lines="生产行日志缺证",
                    classification="仅有最终块角色" if task else "分类日志缺证",
                    order="恢复过程缺证",merge="合并过程缺证",protection="基准要求保护，生产决策缺证"
                    if r["protect"] else "仅有快照内的公式标签或几何线索",
                    collision="有冲突排除记录" if issue else "无匹配冲突记录",
                    accepted="独立数组缺证",tasks="可关联任务块" if task else "无对应任务证据",
                    calls="有同批请求候选" if any(ev["calls"] for ev,_ in references) else "无直接关联",
                    display="快照有非空译文" if seen else "无对应译文证据")
        out.append(dict(id=k,paragraph=r["paragraph"],page=r["page"],role=r["type"],batch=batch,
                        stages=stages,lines=r["lines"],boxes=r["boxes"],original=r["raw"],
                        normalized=r["text"],source_ranges=r["main_ranges"],
                        main=len(main),events=[e["id"] for e,_ in references],color=color,
                        flags=list(dict.fromkeys(notes)),investigate=color not in ("gray","green"),
                        counts={key:len(v) for key,v in masks.items()},
                        ranges={key:intervals(v) for key,v in masks.items()},
                        gaps=chunks(unknown,r,maps[k]),duplicates=chunks(dup,r,maps[k])))
    return out


def echo_candidates(tasks,by_id):
    """Flag common target wording for inspection. Never count it as repeated source."""
    echoes=[]
    for a,b in zip(tasks,tasks[1:]):
        left,right=[by_id[k].get("full") or by_id[k]["snapshot"] or "" for k in (a,b)]
        if not left or not right:
            continue
        hit=SequenceMatcher(None,left,right,autojunk=False).find_longest_match()
        if hit.size>=8 or (hit.size>=4 and hit.size==min(len(left),len(right))):
            echoes.append(dict(blocks=[a,b],wording=left[hit.a:hit.a+hit.size],status="文字重合线索，需核对"))
    return echoes


def paragraphs(pars,regions,events,batch):
    current=index(regions)
    by_id=index(events)
    result=[]
    for p in pars:
        rows=[current[k] for k in p["regions"] if k in current]
        if not rows:
            continue
        ids=list(dict.fromkeys(i for row in rows for i in row["events"]))
        tasks=[k for k in ids if by_id[k]["kind"]=="segment"]
        counts={key:sum(row["counts"][key] for row in rows) for key in rows[0]["counts"]}
        main=sum(x["main"] for x in rows)
        flags=list(dict.fromkeys(note for row in rows for note in row["flags"]))
        echoes=echo_candidates(tasks,by_id)
        if echoes:
            flags.append("相邻译文文字重合，待核对")
        if len(rows)!=len(p["regions"]):
            flags.append("仅当前页样例")
        state=("全部排除" if counts["excluded"]==main else "部分进入" if 0<counts["task"]<main else
               "全部进入" if counts["task"]==main else "排除与缺证" if counts["excluded"] else "无任务证据")
        result.append(dict(id=p["id"],batch=batch,pages=p["pages"],type=p["type"],order=p["order"],
                           regions=[row["id"] for row in rows],text=p["text"],main=main,**counts,
                           tasks=tasks,echoes=echoes,issues=[k for k in ids if k not in tasks],
                           displays=[k for k in tasks if by_id[k]["snapshot"]],flags=flags,state=state,
                           investigate=bool(flags or state!="全部进入")))
    return result


def trace(base,ann,pages,batch):
    check(batch=="live","only a single historical live batch is supported")
    rs,maps=sources(ann,base)
    items=[r for r in rs.values() if "parent" not in r and r["page"] in pages]
    events=match_page(items,list(records(base,batch,pages)),batch)
    for ev in events:
        for match in ev["matches"]:
            key=match["region"]
            match["spans"]=chunks(expand(match["offsets"]),rs[key],maps[key])
    rows=summarize(items,maps,events,batch)
    ps=paragraphs(read(ann/"paragraphs.jsonl"),rows,events,batch)
    return rows,events,ps
