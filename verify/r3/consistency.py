"""Check ordered provenance against independent editorial decisions and raw PDF lines."""
from collections import Counter
from baseline import normalize, numbers, read
from pdf_source import digest


def check(condition, label):
    if not condition:
        raise ValueError(label)


def fact_spans(region, mapping, anchors):
    results = []
    for literal, pos in anchors:
        end = pos + len(literal)
        check(0 <= pos < end <= len(region["text"]) and region["text"][pos:end] == literal,
              region["id"]+" fact literal / unit")
        left, right = mapping["to_raw"][pos][0], mapping["to_raw"][end-1][1]
        results.append(dict(value=literal, normalized_range=[pos,end], raw_range=[left,right],
                            raw=region["raw"][left:right],
                            lines=[line for line,a,b in mapping["line_offsets"] if left < b and right > a],
                            surrounding=region["text"][max(0,pos-48):end+48]))
    return results


def facts(ann, spec, regions, maps, rules):
    records = read(ann/"facts.jsonl")
    check(len(records) == len(spec["facts"]), "facts inventory")
    for n, (row, definition) in enumerate(zip(records, spec["facts"]), 1):
        key, context, metric, values, meaning = definition
        rid = "R"+str(key)
        r, m = regions[rid], maps[rid]
        label = f"F{n:03}"
        contract = dict(id=label, region=rid, page=r["page"], paragraph=r["paragraph"],
                        context=context, metric=metric, values=values, interpretation=meaning,
                        source_text=r.get("reading_text",r["text"]), target_checked=False)
        check(all(row.get(k) == v and k in row for k,v in contract.items()), label+" owner / context / value")
        literals = values.split(" / ")
        if rules:
            entry = rules["anchors"][label]
            check(entry["region"]==rid and [v[0] for v in entry["values"]][:len(literals)]==literals,
                  label+" anchor definition")
            anchors = entry["values"]
        else:
            anchors = [(v,r["text"].find(v)) for v in literals]
        spans = fact_spans(r,m,anchors)
        if rules:
            check(row.get("spans")==spans and all(s["lines"] for s in spans), label+" fact raw span")
            for s in spans:
                left,right=s["raw_range"]
                check(r["raw"][left:right]==s["raw"], label+" raw fact")


def reconcile(root, ann, frozen, r, maps, lines, raw, pars, protected, qs, stats):
    spec = read(ann/"editorial.json")
    check(spec["version"]==frozen["version"] and spec["pdf_sha256"]==frozen["pdf_sha256"],"version")
    rules = None
    if "parent_sha256" in frozen:
        old = root/"annotations"
        check(digest(old/"baseline.json")==frozen["parent_sha256"],"candidate changed")
        rules = read(ann/"decisions.json")
        check(rules["parent_sha256"]==frozen["parent_sha256"], "decisions provenance")
        previous = read(old/"editorial.json")
        previous["version"] = spec["version"]
        for change in rules.get("formula_corrections",[]):
            values=previous["formula"][change["region"][1:]]
            check(values[change["index"]]==change["before"],"incorrect previous anchor")
            values[change["index"]]=change["after"]
        if "formula_anchors" in rules:
            check({k:o["range"] for k,o in protected.items() if o["type"]=="行内公式"}==
                  rules["formula_anchors"],"inline formula position / same-letter mismatch")
        for q in previous["review"]:
            q[1] = rules["decisions"][q[0]]["regions"]
        check(spec==previous, "unexpected change in reviewed editorial source")
        check(set(rules["anchors"])=={v["id"] for v in read(old/"facts.jsonl")},"anchor inventory")
    check(len(qs)==len(spec["review"]), "decision inventory")
    for q, (ref, ids, *_) in zip(qs, spec["review"]):
        check(q["id"]==ref and q["regions"]==ids and set(ids)<=r.keys(), "decision scope")
        check(q["status"]==("口径已确认" if rules else "待人工确认"),"review state")
    retained = {"L%02d-%03d"%tuple(map(int,v.split("."))) for v in spec["keep_hyphens"].split()}
    expected, graph, order = {}, [], []
    def edge(kind, a, b, desc=""):
        graph.append((kind,a,b,desc))
    for rank, rule in enumerate(spec["regions"],1):
        key, role, selection, *parent = rule.split()
        page = int(key[:-2])
        rid = "R"+key
        order.append(rid)
        region, m = r[rid], maps[rid]
        trans = role in spec["translate"]
        pid = "P"+(parent or [key])[0] if trans or parent else None
        check((region["order"],region["page"],region["paragraph"],region["type"],region["translate"]) ==
              (rank,page,pid,spec["roles"][role][0],trans),rid+" type / owner / order")
        if pid:
            expected.setdefault(pid,[]).append(rid)
        ids = [] if selection=="-" else [f"L{page:02}-{i:03}" for i in numbers(selection)]
        check(region["lines"]==ids, rid+" line membership")
        offsets, start, keep = [], 0, set()
        for lid in ids:
            check(lines[lid]==dict(raw[lid],region=rid) and raw[lid]["page"]==page, lid+" line provenance")
            end=start+len(raw[lid]["raw"])
            offsets.append([lid,start,end])
            if lid in retained:
                keep.add(end-1)
            start=end+1
            edge("原始行归属",lid,rid)
        check(m["line_offsets"]==offsets,rid+" line offsets")
        text, back, dropped = normalize(region["raw"],keep,spec["corrections"])
        check((text,back,dropped)==(m["normalized"],m["to_raw"],m["deleted"]),rid+" ordered normalization")
        # Check monotonicity and partition independently of the normalizer.
        spans = []
        for i,pair in enumerate(m["to_raw"]):
            lo,hi=pair
            check(0<=lo<hi<=len(region["raw"]),rid+" raw range")
            if spans and spans[-1]==pair:
                continue
            check(not spans or lo>=spans[-1][1],rid+" backwards offset")
            spans.append(pair)
        pos = 0
        for lo,hi in sorted(spans + m["deleted"]):
            check(lo==pos and hi>lo,rid+" missing or duplicated source")
            pos=hi
        check(pos==len(region["raw"]),rid+" source tail")
        declared = spec["display"].get(key,spec["labels"].get(key,text))
        check(region["text"]==declared,rid+" normalized text")
        children=[z for z in r.values() if z.get("parent")==rid]
        check([x["id"] for x in children]==region["objects"],rid+" child ownership")
        for obj in reversed(children):
            check(obj["paragraph"]==pid and obj["page"]==page and obj["protect"],rid+" child parent")
            edge("内嵌保护",rid,obj["id"],obj["type"])
            if "range" in obj:
                i,j = obj["range"]
                check(0<=i<j<=len(back) and obj["raw_range"]==[back[i][0],back[j-1][1]],rid+" child offsets")
                part = m["normalized"][i:j]
                check(obj["text"]==spec["inline_canonical"].get(part,part),rid+" child transcription")
                text=text[:i]+obj["text"]+text[j:]
        if trans:
            check(text==region["reading_text"],rid+" reading text")
        for tag in region.get("tags",[]):
            edge("附加分类",rid,pid,tag)
    check(order==list(maps)==[k for k in r if "parent" not in r[k]],"regional order")
    check(all(r[k]==x for k,x in protected.items()),"protected copy mismatch")
    check(list(expected)==list(pars),"paragraph sequence")
    for i,(pid, ids) in enumerate(expected.items(),1):
        p = pars[pid]
        check(p["order"]==i and p["regions"]==ids and p["type"]==r[ids[0]]["type"]
              and p["cross_page"]==(len(p["pages"])>1),pid+" paragraph order")
        check(p["text"]=="\n".join(r[x].get("reading_text",r[x]["text"]) for x in ids)
              and p["raw"]=="\n".join(r[x]["raw"] for x in ids),pid+" paragraph source")
        members={r[x]["type"] for x in ids if r[x]["translate"]}
        check(len(members)==1 or members<={"绕排正文","普通正文"},pid+" incompatible roles")
        check(all(r[x]["translate"] or r[x]["type"]=="独立公式" for x in ids),pid+" invalid protected member")
        for x,y in zip(ids,ids[1:]):
            delta=r[y]["page"]-r[x]["page"]
            check(delta in (0,1),pid+" page sequence")
            edge("跨页延续" if delta else "段内续接",x,y,pid)
    for x,y in zip(pars,list(pars)[1:]):
        edge("逻辑阅读顺序",x,y,"编排次序，浮动题注和脚注按各自锚点独立阅读")
    for x,y in spec["links"].items():
        check(r["R"+x]["type"] in ("图片","表格") and r["R"+y]["type"]=="图表题注","caption type")
        edge("图表题注","R"+x,"R"+y)
    for x,y in spec["notes"].items():
        anchors=[k for k in r["R"+x]["objects"] if r[k]["type"]=="脚注标号"]
        check(len(anchors)==1 and r["R"+y]["type"] in ("解释性脚注","纯链接脚注"),"note anchor")
        edge("脚注指向",anchors[0],"R"+y)
    actual=[(v["kind"],v["source"],v["target"],v["detail"]) for v in read(ann/"relations.jsonl")]
    check(Counter(actual)==Counter(graph) and len(actual)==len(set(actual)), "relation graph inconsistent")
    check(stats["cross"]==sum(p["cross_page"] for p in pars.values()), "cross total")
    facts(ann,spec,r,maps,rules)
    if rules:
        check(rules["whole_annotation_human_approved"] is False, "unsupported review claim")
        check(all(q["recommendation"]==rules["decisions"][q["id"]]["decision"] for q in qs),
              "decision wording")
