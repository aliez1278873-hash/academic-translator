"""Reconcile a source-only candidate with both PDF readers and its raw UTF-8 ledgers."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import unicodedata

from PIL import Image
from baseline import read
from pdf_source import digest


def require(condition, label):
    if not condition:
        raise ValueError(label)


def index(rows):
    result = {r["id"]:r for r in rows}
    require(len(rows) == len(result), "duplicate id")
    return result


def expand(spans):
    ids = [i for a,b in spans for i in range(a,b)]
    require(ids == sorted(set(ids)), "overlapping spans")
    return set(ids)


def letters(s):
    return Counter(c for c in unicodedata.normalize("NFKC",s) if c.isalnum())


def validate(root, ann=None):
    ann = ann or root/"annotations"
    source = root/"source"
    frozen = read(ann/"baseline.json")
    for k,expected in frozen["files"].items():
        directory,name = k.split("/")
        require(directory in ("annotations","source") and Path(name).name==name,"bad path")
        require(digest((ann if directory=="annotations" else source)/name)==expected,k)
    doc = read(source/"document.json")
    require(frozen["pdf_sha256"]==doc["pdf_sha256"],"PDF identity")
    glyph = index(read(source/"glyphs.jsonl"))
    raw = index(read(source/"lines.jsonl"))
    r = index(read(ann/"regions.jsonl"))
    lines = index(read(ann/"lines.jsonl"))
    pars = index(read(ann/"paragraphs.jsonl"))
    maps = index(read(ann/"normalization.jsonl"))
    art = index(read(ann/"graphics.jsonl"))
    protected = index(read(ann/"protected.jsonl"))
    stats = read(ann/"statistics.json")
    qs = read(ann/"review.json")
    require(set(raw)==set(lines),"line inventory")
    require(set(art)==set(index(read(source/"graphics.jsonl"))),"graphics inventory")
    require(set(maps)=={k for k in r if not r[k].get("parent")},"mapping inventory")
    require(set(protected)=={k for k in r if r[k]["protect"]},"protection inventory")
    require(all(x["owner"] and (not x["owner"].startswith("R") or x["owner"] in r)
                for x in art.values()),"graphic owner")
    require(Counter(g for l in lines.values() for g in l["glyphs"])==Counter(glyph.keys()),"glyph coverage")
    require(Counter(l for k in maps for l in r[k]["lines"])==Counter(raw.keys()),"line coverage")
    cid = []
    for g in glyph.values():
        lid = g["line"]
        a,b = g["range"]
        require(raw[lid]["raw"][a:b] == g["raw"],g["id"])
        if g["raw"].startswith("(cid:"):
            parent = r[lines[lid]["region"]]
            offset = next(start for line,start,_ in maps[parent["id"]]["line_offsets"] if line==lid)
            part = parent if parent["protect"] else next((r[k] for k in parent["objects"]
                if r[k]["raw_range"][0]<=offset+a and r[k]["raw_range"][1]>=offset+b),None)
            require(part and part["protect"] and part["status"]=="待人工确认",g["id"])
            cid.append(dict(glyph=g["id"],cid=g["cid"],page=g["page"],box=g["box"],region=part["id"]))
    pages = {i["page"]:i for i in doc["pages"]}
    for k,x in r.items():
        require(x["translate"]!=x["protect"],k)
        require(x["status"] in ("AI 语义复核通过","自动化验证通过","未通过","待人工确认"),k)
        require(not x["paragraph"] or x["paragraph"] in pars,k)
        p = pages[x["page"]]
        require(x["boxes"] and all(0<=a<c<=p["width"] and 0<=b<d<=p["height"]
                for a,b,c,d in x["boxes"]),k)
        if "parent" in x:
            require(k in r[x["parent"]]["objects"],k)
            if "raw_range" in x:
                a,b=x["raw_range"]
                require(r[x["parent"]]["raw"][a:b]==x["raw"],k)
            continue
        m = maps[k]
        require(x["raw"]=="\n".join(raw[l]["raw"] for l in x["lines"]),k)
        for lid,a,b in m["line_offsets"]:
            require(lines[lid]["region"]==k and x["raw"][a:b]==raw[lid]["raw"],lid)
        require(len(m["normalized"])==len(m["to_raw"]),k)
        positions = {i for a,b in m["to_raw"]+m["deleted"] for i in range(a,b)}
        require(positions==set(range(len(x["raw"]))),k)
        main, lang = expand(m["main_ranges"]),expand(m["language_ranges"])
        require(len(lang)==x["language"] and len(main)==x["main"] and lang<=main,k)
        if x["translate"]:
            expected={i for i,c in enumerate(x["text"]) if not c.isspace()}
            for obj in x["objects"]:
                a,b=r[obj]["range"]
                expected.difference_update(range(a,b))
            require(expected==main,k)
            expected={i for i in main if x["text"][i].isalpha()}
            for a,b,term in m["retained_terms"]:
                require(x["text"][a:b]==term,k)
                expected.difference_update(range(a,b))
            require(expected==lang,k)
    require([p["page"] for p in stats["pages"]]==list(pages),"page roster")
    diffs = {}
    for p in stats["pages"]:
        n=p["page"]
        with Image.open(source/f"p{n}.png") as pic:
            require(pic.size==tuple(round(pages[n][d]*doc["dpi"]/72) for d in ("width","height")),f"image {n}")
            pic.verify()
        require(digest(source/f"p{n}.png")==pages[n]["image_sha256"],f"render {n}")
        left=letters("".join(re.sub(r"\(cid:\d+\)","",l["raw"]) for l in raw.values() if l["page"]==n))
        right=letters(read(source/f"p{n}.json")["secondary_text"])
        if left!=right:
            diffs[n]={"miner_only":dict(left-right),"pypdf_only":dict(right-left)}
        counted=[x for x in r.values() if x["translate"] and x["page"]==n]
        require(set(p["ids"])=={x["paragraph"] for x in counted},f"paragraph ownership {n}")
        for field in ("main","language"):
            require(sum(x[field] for x in counted)==p[field],f"page {n} {field}")
    require(json.loads(json.dumps(diffs))==read(ann/"editorial.json").get("reader_differences",{}),
            "unreviewed parser disagreement")
    for field in ("main","language","paragraphs"):
        require(sum(x[field] for x in stats["categories"])==stats[field],field)
        require(sum(x["starts" if field=="paragraphs" else field] for x in stats["pages"])==stats[field],field)
    require(len(pars)==stats["paragraphs"],"duplicate paragraph")
    for k,p in pars.items():
        require(p["regions"]==[i for i in maps if r[i]["paragraph"]==k],k)
        require(p["pages"]==list(dict.fromkeys(r[i]["page"] for i in p["regions"])),k)
        require(all(p[f]==sum(r[i][f] for i in p["regions"]) for f in ("main","language")),k)
    from consistency import reconcile
    reconcile(root, ann, frozen, r, maps, lines, raw, pars, protected, qs, stats)
    return dict(status="PASS",scope="source consistency only",pages=len(pages),glyphs=len(glyph),
                lines=len(lines),graphics=len(art),regions=len(r),logical_paragraphs=len(pars),
                main=stats["main"],language=stats["language"],cid_pending=cid,
                reader_differences=diffs,human_approved=0)


if __name__ == "__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("root",type=Path)
    ap.add_argument("--annotations",type=Path)
    args=ap.parse_args()
    print(json.dumps(validate(args.root,args.annotations),ensure_ascii=False))
