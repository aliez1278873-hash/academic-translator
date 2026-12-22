"""Join diagnostic IDs to independently mapped source and compare, without merging runs."""
from collections import defaultdict
from run_manager import check
from trace_source import match_page, intersect, in_box, expand, intervals
from probe_ink import intersection, pixels


def keys(matches):
    return {(m['region'],i) for m in matches for i in expand(m['offsets'])}


def bind(d,history,events,regions,ratio):
    n=d["page"]
    raw={z["id"]:z for z in d["raw"]}
    check(all(z["reason"]!="unclassified" for z in raw.values()),"unclassified item")
    glyph={g['id']:g for g in d["glyphs"]}
    lines={l["id"]:l for l in d["lines"]}
    kept={k["id"]:k for k in d["keep"]}
    nodes=d["nodes"]
    seq=sorted(lines.values(),key=lambda x:x["before"])
    ordered=[g for l in seq for g in l["runs"]]
    check(ordered==[g['id'] for g in glyph.values() if raw[g["source"]]["reason"]=="runs"],"run order")
    check([l["after"] for l in lines.values()]==list(range(len(lines))),"reading order")

    starts={l["runs"][0] for l in seq}
    for c in d["cuts"]:
        c["newLine"]=c["to"] in starts
        check(c["newLine"]==any(c["breaks"].values()),"collectLines divergence")
    for l in seq:
        if "passing" in l:
            check(bool(l['passing'])==bool(l.get('keep')),"keep decision mismatch")
    check(len(ordered)==len(set(ordered)) and len(d["cuts"])==max(0,len(ordered)-1),"glyph run cardinality")
    tasks=[x["id"] for x in d["tasks"]]
    check(tasks==[z["id"] for z in nodes if z["accepted"]],"task order differs or chunked")
    from request_audit import strict_requests
    strict_requests(d)
    # The baseline comparison is fail-closed for this fixed reproduction.
    blocks=[z["block"] for z in history["segments"]]
    check(d["layout"]["blocks"]==blocks and d["layout"]["reviewReasons"]==history["issues"],"historical output differs")
    records=[]
    for z in nodes:
        records.append(dict(page=n,batch='probe',id=z['id'],box=z["box"],text=z["text"],
                            labels=[f["label"] for f in z['formulas']] if z["accepted"] else []))
    matches=match_page(list(regions.values()),records,"probe")
    eligible={k:expand(z['main_ranges']) for k,z in regions.items() if z["page"]==n and z["translate"]}
    need={(k,i) for k,indices in eligible.items() for i in indices}
    found=set()
    edges=[]
    objects=d["images"]+d["keep"]+nodes
    byid={o["id"]:o for o in objects}
    check(len(byid)==len(objects),"duplicated ID")
    for o in objects:
        o['outcome']=("accepted" if o.get("accepted") else "rejected") if 'candidate' in o else "protected"
        if 'candidate' in o:
            o['paddedErase']=[i/ratio for i in pixels(o["erase"],ratio,1)]
    issues=[e for e in events if e['page']==n and e["kind"]=="issue"]
    for z,ev in zip(nodes,matches):
        z["matches"]=ev["matches"]
        z["chars"]=len(keys(ev["matches"]))
        z["paragraphs"]=sorted({m["paragraph"] for m in ev["matches"]})
        check(not found & keys(ev["matches"]),"double-counted offsets")
        found.update(keys(ev["matches"]))
        for lid in z["lines"]:
            lines[lid]["block"]=z["id"]
        collisions=[]
        for o in objects:
            if z is o:continue
            width,height=intersect(z["box"],o["box"])
            if width>0 and height>0:
                collisions.append(o["id"])
                edges.append(dict(block=z["id"],other=o["id"],id=z["id"]+"-hit"+str(len(collisions)),
                    page=n,trigger=len(collisions)==1,intersection=intersection(z["box"],o["box"]),
                    width=width,height=height,area=width*height))
        check((collisions or [None])[0]==z.get("first") and bool(collisions)!=bool(z["accepted"]),"first hit")
        if collisions:
            issue=issues.pop(0)
            check(issue["text"]==z["text"] and issue["box"]==z["box"] and
                  issue["obstacle"]==byid[collisions[0]]["box"],"wrong comparison event")
        else:
            issue=next(x for x in events if x["id"]==z["id"])
        check(keys(issue["matches"])==keys(z["matches"]),"changed independent alignment")
        z.update(historicalComparison=issue["id"],intersections=collisions)
    check(not issues,"unmatched issues")
    for e in edges:
        a,o=byid[e['block']],byid[e['other']]
        same=bool(set(a['paragraphs'])&set(o.get('paragraphs',[])))
        kind=o.get("reason",o.get("role","image"))
        if same:
            kind="同段绕排转通栏" if len(a["matches"]+o["matches"])>2 or a["matches"][0]["region"]!=o["matches"][0]["region"] else "同段技术分片"
        elif kind=="displayMath":kind="独立公式邻接"
        elif kind=="noProse":kind="数字尾行" if a['role']=='footnote' else "公式分片邻接"
        elif kind=="noAnchor":kind="行内公式下标与短词"
        elif "caption" in {m["role"] for m in (a,o) if "role" in m} or any(
          regions[m["region"]]["type"]=="图表题注" for m in a["matches"]+o.get("matches",[])):
            kind="题注与正文"
        elif o.get("role")=="body":kind="邻段边缘"
        e.update(sameParagraph=same,kind=kind,mutual=e['trigger'] and o.get("first")==a["id"],
                 reverse=o.get("first")==a["id"])
    # The production collision check uses the nominal box. The later renderer expands by one pixel.
    for z in nodes:
        z["nearErase"]=[o["id"] for o in objects if o is not z and min(intersect(z["paddedErase"],o["box"]))>0]
        z["actualErase"]=z["paddedErase"] if z["accepted"] else None
        z["idScope"]="current-page"
    d["edges"]=edges
    check(found<=need,"out of domain")
    d["tails"]=[]
    for rid in eligible:
        for start,end in intervals(i for k,i in need-found if k==rid):
            reg=regions[rid]
            value=reg["text"][start:end]
            # Require exact text and every independent center in one retained production run.
            choices=[(l,g) for l in lines.values() if l.get("keep") for g in (glyph[j] for j in l["runs"])
                if value==g["str"] and all(in_box([g["x"],g["y"],g["x"]+g["w"],g["y"]+g["h"]],reg["points"][i])
                                           for i in range(start,end))]
            check(len(choices)==1,"unresolved or ambiguous retained range")
            l,g=choices[0]
            d["tails"].append(dict(page=n,region=rid,paragraph=reg['paragraph'],offsets=[start,end],text=value,
                raw=g["source"],glyph=g["id"],line=l["id"],keep=l["keep"],cause=kept[l["keep"]]["reason"],
                blocks=[e["block"] for e in edges if e["other"]==l["keep"]],
                firstFor=[e["block"] for e in edges if e["other"]==l["keep"] and e["trigger"]]))
    d["counts"]=dict(page=n,raw=len(raw),runs=len(glyph),lines=len(lines),keep=len(kept),
        candidates=len(nodes),accepted=len(tasks),issues=sum(e['trigger'] for e in edges),
        edges=len(edges),main=len(need),retained=len(need-found),
        associated=sum(z["chars"] for z in nodes if z["accepted"]),excluded=sum(z["chars"] for z in nodes if not z["accepted"]))
    return d["counts"]


def components(edges):
    graph=defaultdict(set)
    for e in edges:
        a,b=e["block"],e["other"]
        graph[a].add(b)
        graph[b].add(a)
    groups=[]
    while graph:
        todo=[next(iter(graph))]
        group=[]
        while todo:
            node=todo.pop()
            if node in graph:
                group.append(node)
                todo.extend(sorted(graph.pop(node)))
        groups.append(group)
    return groups

