"""Compile an independent, manually reviewed map of PDF text lines into a frozen candidate."""
import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from pdf_source import digest, save


def read(path):
    text = path.read_text(encoding="utf-8-sig")
    return [json.loads(x) for x in text.splitlines()] if path.suffix == ".jsonl" else json.loads(text)


def csv_file(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict))
                             else ("'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v)
                             for k, v in row.items()})


def numbers(ranges):
    for pair in ranges.split(","):
        a, _, b = pair.partition("-")
        yield from range(int(a), int(b or a)+1)


def bounds(boxes):
    return [fn(b[j] for b in boxes) for j, fn in enumerate((min, min, max, max))]


def ranges(mask):
    return [[m.start(), m.end()] for m in re.finditer("1+", "".join("1" if x else "0" for x in mask))]


def normalize(raw, retain, corrections):
    """Half-open raw offsets in the joined region; preserve deletions and expansions."""
    if "" in corrections:
        raise ValueError("empty replacement anchor")
    text, mapping, dropped = [], [], []
    i = 0
    while i < len(raw):
        a = i
        token = next((s for s in corrections if raw.startswith(s, i)), raw[i])
        if token not in corrections and token.isalpha():
            # A combining accent belongs to the same normalization span.
            while i+len(token) < len(raw) and unicodedata.combining(raw[i+len(token)]):
                token += raw[i+len(token)]
        i += len(token)
        value = corrections.get(token, unicodedata.normalize("NFC", token))
        if token in "ﬀﬁﬂﬃﬄ":
            value = unicodedata.normalize("NFKC", token)
        if raw.startswith("-\n", a) and a not in retain:
            value = ""
        if token == "\n":
            value = "" if a and raw[a-1] in "-–" else " "
        if token == " " and raw[i:i+1] == ",":
            value = ""
        if not value:
            dropped.append([a, i])
        text.extend(value)
        mapping.extend([[a, i]]*len(value))
    return "".join(text), mapping, dropped


def selections(text, key, role, spec):
    """Disjoint protected spans. Literal matches are annotation anchors, never production rules."""
    spans = []
    def add(a, b, kind):
        if a < 0 or b <= a or any(a < y and b > x for x,y,_ in spans):
            raise ValueError((key, kind, a, b, spans))
        spans.append((a, b, kind))
    start = 0
    for pattern in spec.get("formula", {}).get(key, []):
        if isinstance(pattern, str):
            pos, val = text.find(pattern, start), pattern
        else:
            context, val, *relative = pattern
            offset = text.index(context)
            local = relative[0] if relative else context.index(val)
            if not context.startswith(val, local):
                raise ValueError("invalid formula anchor")
            pos = offset + local
        add(pos, pos+len(val), "行内公式")
        start = pos+len(val)
    for pat, kind in [(r"\[\d+(?:,\s*\d+)*\]", "引用编号"),
                      (r"\b(?:Figure|Table|Sections?) \d+(?:\.\d+)*(?:-\d+\.\d+)?", "交叉引用"),
                      (r"https?://[^\s]+(?<!\.)", "URL")]:
        for m in re.finditer(pat, text):
            add(*m.span(), "图表编号" if role == "C" and not m.start() else kind)
    if role == "H" and (m:=re.match(r"\d+(?:\.\d+)*\b", text)):
        add(*m.span(), "章节编号")
    if role in ("F", "L"):
        add(*re.match(r"\d+",text).span(), "脚注标号")
    if key in spec["notes_anchor"]:
        anchor = spec["notes_anchor"][key]
        pos = text.index(anchor) + re.search(r"\d+(?=\.?$)",anchor).start()
        add(pos, pos+1, "脚注标号")
    return sorted(spans)


def make_masks(text, spans, terms):
    main = [not c.isspace() for c in text]
    for a,b,_ in spans:
        main[a:b] = [False]*(b-a)
    language = [v and c.isalpha() for v,c in zip(main,text)]
    names = []
    for m in terms.finditer(text):
        a,b = m.span()
        if any(main[a:b]):
            language[a:b] = [False]*(b-a)
            names.append([a,b,m.group()])
    return main, language, names


def compile_map(root, spec):
    src = root/"source"
    doc = read(src/"document.json")
    if doc["pdf_sha256"] != spec["pdf_sha256"]:
        raise ValueError("Editorial specification belongs to a different paper")
    lines = {x["id"]:x for x in read(src/"lines.jsonl")}
    glyphs = {g["id"]:g for g in read(src/"glyphs.jsonl")}
    art = read(src/"graphics.jsonl")
    terms = sorted(spec["literal_terms"], key=len, reverse=True)
    term_re = re.compile(r"(?<![a-zA-Z])(?:" + "|".join(map(re.escape,terms)) +
                         r"|top(?=-[15])|[MK](?= )|[a-zA-Z](?=\. ))(?![a-zA-Z])")
    retain = {"L%02d-%03d"%tuple(map(int,s.split("."))) for s in spec["keep_hyphens"].split()}
    pending = {rid for _,ids,*_ in spec["review"] for rid in ids}
    rows, maps, owners, pars, objects = [], [], {}, {}, []
    dimensions = dropout = 0
    for order, line in enumerate(spec["regions"],1):
        key,role,nos,*parent = line.split()
        rid, page = "R"+key, int(key[:-2])
        kind, reason = spec["roles"][role]
        reason = spec["rationale"].get(key,reason)
        translate = role in spec["translate"]
        pid = "P"+(parent or [key])[0] if translate or parent else None
        selected = [lines[f"L{page:02}-{j:03}"] for j in numbers(nos)] if nos!="-" else []
        raw, positions, retain_offsets, spans = "", [], set(), []
        for item in selected:
            lid = item["id"]
            if lid in owners:
                raise ValueError(f"{lid} assigned twice")
            owners[lid] = rid
            raw += "\n" if raw else ""
            origin = len(raw)
            raw += item["raw"]
            spans.append([lid,origin,len(raw)])
            if lid in retain:
                retain_offsets.add(len(raw)-1)
            for gid in item["glyphs"]:
                g = glyphs[gid]
                positions.append((origin+g["range"][0],origin+g["range"][1],g))
        text, mapping, dropped = normalize(raw, retain_offsets, spec.get("corrections",{}))
        boxes = spec["boxes"].get(key) or [x["box"] for x in selected]
        if not boxes:
            raise ValueError(f"No boxes for {rid}")
        record = dict(id=rid,page=page,order=order,type=kind,paragraph=pid,
            lines=[s[0] for s in spans],raw=raw,text=text,boxes=boxes,objects=[],
            translate=translate,protect=not translate,reason=reason,
            confidence=.93 if rid in pending else .99,status="待人工确认" if rid in pending else "AI 语义复核通过",
            main=0,language=0,tags=[])
        if role in ("E","I"):
            record["transcription"] = spec["display" if role=="E" else "labels"][key]
            record["text"] = record["transcription"]
        rows.append(record)
        if role in ("E","I","D","L","R","U","Z"):
            objects.append(record)
        if pid:
            if pid not in pars and not translate:
                raise ValueError(f"Missing paragraph anchor for {rid}")
            par = pars.setdefault(pid,dict(id=pid,order=len(pars)+1,type=kind,regions=[],pages=[],
                              main=0,language=0,text="",objects=[],status="AI 语义复核通过"))
            if page not in par["pages"]:
                par["pages"].append(page)
            par["regions"].append(rid)
            if rid in pending:
                par["status"]="待人工确认"
            if not translate:
                par["objects"].append(rid)
        entry = dict(id=rid,line_offsets=spans,normalized=text,to_raw=mapping,deleted=dropped,
                     main_ranges=[],language_ranges=[],retained_terms=[])
        maps.append(entry)
        if key in spec["image_text"]:
            parts,label = spec["image_text"][key]
            child = dict(record,id=rid+"-01",type="图片内部文字",parent=rid,boxes=parts,
                         text=label,transcription=label,reason="图内标签为图形或像素，不伪造 PDF 文本对象。",objects=[])
            rows.append(child)
            objects.append(child)
            record["objects"].append(child["id"])
        if not translate and role != "L":
            continue
        cuts = selections(text, key, role, spec)
        main, language, names = make_masks(text, cuts, term_re)
        if not translate:
            main = language = [False]*len(text)
            names = []
        dimensions += sum(sum(main[m.start():m.end()]) for m in re.finditer(spec["dimensions"],text))
        dropout += sum(len(m.group()) for m in re.finditer(r"\bdropout\b", text, re.I))
        entry.update(main_ranges=ranges(main),language_ranges=ranges(language),retained_terms=names)
        record.update(main=sum(main),language=sum(language))
        if translate:
            par["main"] += sum(main)
            par["language"] += sum(language)
        for j,(a,b,what) in enumerate(cuts,1):
            start,end = mapping[a][0],mapping[b-1][1]
            byline = defaultdict(list)
            for x,y,g in positions:
                if start < y and end > x:
                    byline[g["line"]].append(g["box"])
            if not byline:
                raise ValueError((rid, text[a:b], "no glyph"))
            value = text[a:b]
            child = dict(id=f"{rid}-{j:02}",page=page,order=order,parent=rid,type=what,
                         paragraph=pid,lines=list(byline),raw=raw[start:end],range=[a,b],
                         raw_range=[start,end],text=spec["inline_canonical"].get(value,value),
                         boxes=[bounds(seq) for seq in byline.values()],translate=False,protect=True,
                         reason="保护嵌入对象，周围普通词和句读仍属于正文。",objects=[],
                         confidence=0.9 if "(cid:" in value else .99,
                         status="待人工确认" if "(cid:" in value else "AI 语义复核通过",main=0,language=0)
            rows.append(child)
            objects.append(child)
            record["objects"].append(child["id"])
            if pid:
                par["objects"].append(child["id"])
        if translate:
            reading = text
            for child in reversed(rows[-len(cuts):] if cuts else []):
                a,b = child["range"]
                reading = reading[:a]+child["text"]+reading[b:]
            record["reading_text"] = reading
    if set(lines)!=set(owners):
        raise ValueError(sorted(set(lines)-set(owners)))
    for lid,rid in owners.items():
        lines[lid]["region"] = rid
    by_id = {r["id"]:r for r in rows}
    for pid,par in pars.items():
        par["text"] = "\n".join(by_id[r].get("reading_text",by_id[r]["text"]) for r in par["regions"])
        par["raw"] = "\n".join(by_id[r]["raw"] for r in par["regions"])
        par["cross_page"] = len(par["pages"])>1
        for k in par["regions"]:
            region = by_id[k]
            if par["cross_page"] and region["translate"]:
                region["tags"].append("跨页延续正文")
            if par["type"]=="绕排正文" and region["translate"]:
                region["tags"].append("图表绕排正文")
    owner = {}
    for k,v in spec["graphic_owner"].items():
        p,ns = k.split(".")
        for n in numbers(ns):
            key = f"D{int(p):02}-{n:04}"
            if key in owner:
                raise ValueError(key)
            owner[key] = v
    if set(owner) != {x["id"] for x in art}:
        raise ValueError("Unassigned drawing operations")
    for x in art:
        x["owner"] = owner[x["id"]]
        x["protect"] = True
    review = [dict(id=q,regions=ids,issue=what,recommendation=rec,
        impact=impact.format(dimensions=dimensions,dropout=dropout),status="待人工确认")
        for q,ids,what,rec,impact in spec["review"]]
    return doc, rows, maps, list(pars.values()), objects, review, list(lines.values()), art

def outputs(root, spec, out):
    doc, rows, maps, pars, objects, review, lines, art = compile_map(root,spec)
    index = {r["id"]:r for r in rows}
    rel = []
    def link(kind,a,b,extra=""):
        rel.append(dict(kind=kind,source=a,target=b,detail=extra))
    for p in pars:
        for a,b in zip(p["regions"], p["regions"][1:]):
            link("跨页延续" if index[a]["page"] != index[b]["page"] else "段内续接",a,b,p["id"])
    for a,b in zip(pars,pars[1:]):
        link("逻辑阅读顺序",a["id"],b["id"],"编排次序，浮动题注和脚注按各自锚点独立阅读")
    for a,b in spec["links"].items():
        link("图表题注","R"+a,"R"+b)
    for a,b in spec["notes"].items():
        anchor = next(x for x in objects if x.get("parent")=="R"+a and x["type"]=="脚注标号")
        link("脚注指向",anchor["id"],"R"+b)
    for r in rows:
        if r.get("tags") and r.get("parent") is None:
            for tag in r["tags"]:
                link("附加分类",r["id"],r["paragraph"],tag)
    for x in rows:
        if x.get("parent"):
            link("内嵌保护",x["parent"],x["id"],x["type"])
    for x in lines:
        link("原始行归属",x["id"],x["region"])
    facts = []
    for i,(key,context,metric,value,meaning) in enumerate(spec["facts"],1):
        r=index[f"R{key}"]
        facts.append(dict(id=f"F{i:03}",page=r["page"],region=r["id"],paragraph=r["paragraph"],
            context=context,metric=metric,values=value,interpretation=meaning,
            source_text=r.get("reading_text",r["text"]),status="AI 语义复核通过",target_checked=False))
    def count(lst):
        return dict(main=sum(x["main"] for x in lst),language=sum(x["language"] for x in lst))
    pages=[]
    for p in doc["pages"]:
        n=p["page"]
        subset=[x for x in rows if x["page"]==n and x["translate"]]
        ids=list(dict.fromkeys(x["paragraph"] for x in subset))
        pages.append(dict(page=n,**count(subset),glyphs=p["glyphs"],lines=sum(l["page"]==n for l in lines),
            paragraphs=len(ids),starts=sum(x["pages"][0]==n for x in pars),ids=ids,
            cross=[x["id"] for x in pars if n in x["pages"] and x["cross_page"]],
            protected=dict(Counter(x["type"] for x in objects if x["page"]==n))))
    cats=[]
    for kind in dict.fromkeys(x["type"] for x in pars):
        group=[x for x in pars if x["type"]==kind]
        cats.append(dict(type=kind,paragraphs=len(group),**count(group)))
    stats=dict(**count(pars),paragraphs=len(pars),pages=pages,categories=cats,
        protected=dict(Counter(x["type"] for x in objects)),facts=len(facts),
        cross=sum(x["cross_page"] for x in pars), physical_regions=sum("parent" not in x for x in rows),
        review_items=len(review),unknown_objects=sum(x["type"]=="未确定对象" for x in rows))
    if not out:
        return stats
    out.mkdir(exist_ok=False)
    save(out/"editorial.json",spec)
    for name,data in dict(regions=rows,lines=lines,paragraphs=pars,protected=objects,relations=rel,
                          normalization=maps,facts=facts,graphics=art).items():
        save(out/f"{name}.jsonl",data)
    save(out/"statistics.json",stats)
    save(out/"review.json",review)
    for name,data in dict(objects=rows,paragraphs=pars,statistics=pages,categories=cats,relations=rel,
                          facts=facts,protected=objects,review=review).items():
        keys=list(dict.fromkeys(k for x in data for k in x))
        csv_file(out/f"{name}.csv", [{k:x.get(k,"") for k in keys} for x in data])
    return stats


def freeze(root, spec_file):
    import tempfile
    import os
    spec=read(spec_file)
    target = root/"annotations"
    if target.exists():
        raise FileExistsError("Freeze only into a fresh destination")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage=Path(tmp)/"annotations"
        stats=outputs(root,spec,stage)
        files={f"{folder.name}/{f.name}":digest(f) for folder in (root/"source",stage)
               for f in sorted(folder.iterdir()) if f.is_file()}
        save(stage/"baseline.json",dict(version=spec["version"],pdf_sha256=spec["pdf_sha256"],
            status="待人工确认",source_only=True,files=files,scope="原文分母，不表示译文通过"))
        from validate_source import validate
        validate(root,stage)
        os.rename(stage,target)
    return stats


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("spec_file",type=Path)
    ap.add_argument("--freeze",action="store_true")
    args=ap.parse_args()
    result=freeze(args.root,args.spec_file) if args.freeze else outputs(args.root,read(args.spec_file),None)
    print(json.dumps(result,ensure_ascii=False,indent=2))
