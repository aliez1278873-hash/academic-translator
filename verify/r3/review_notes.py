"""Render reviewer excerpts from the original PDF and export compact source-only tables."""
import argparse
import math
import subprocess
from pathlib import Path

from baseline import bounds, csv_file, read
from pdf_source import digest
from validate_source import validate


def render(pdf, region, target):
    x0, y0, x1, y1 = bounds(region["boxes"])
    x, y = max(0, int(x0*3)-20), max(0, int(y0*3)-20)
    w, h = math.ceil(x1*3)-x+20, math.ceil(y1*3)-y+20
    n = str(region["page"])
    path = target / region["id"]
    if path.with_suffix(".png").exists():
        raise FileExistsError(path)
    subprocess.run(["pdftoppm", "-f", n, "-l", n, "-r", "216", "-singlefile", "-png",
                    "-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h),
                    str(pdf), str(path)], check=True)


def export(pdf, root):
    ann, out = root/"annotations", root/"review"
    validate(root)
    if digest(pdf) != read(ann/"baseline.json")["pdf_sha256"]:
        raise ValueError("source PDF changed")
    pictures = out/"details"
    pictures.mkdir(parents=True, exist_ok=False)
    regions = {x["id"]: x for x in read(ann/"regions.jsonl")}
    questions = read(ann/"review.json")
    done = set()
    lines = ["# 待人工确认清单", "", f"共 {len(questions)} 项，均待人工确认。已按建议口径计算候选分母。"
             "接受建议时数字不变，改用备选口径时按各项影响调整。"
             "可直接回复问题编号及决定，未回复的项目保留原状态。", "",
             "局部图直接取自原始 PDF。标识对应[可交互标注页](index.html)，可放大核对上下文。"
             "文本仅供定位，省略号表示此处节选。未解码的数学字形以图为准。", ""]
    for q in questions:
        lines.extend([f"## {q['id']}　{q['issue']}", "", f"**建议**　{q['recommendation']}", "",
                      f"**影响**　{q['impact']}", ""])
        for key in q["regions"]:
            r = regions[key]
            if key not in done:
                render(pdf, r, pictures)
                done.add(key)
            t = " ".join((r.get("reading_text") or r["text"]).split())
            if len(t) > 200:
                t = t[:95] + " … " + t[-95:]
            pos = f"第 {r['page']} 页 · {key} · {r['type']}"
            lines.extend([f"**{pos}**", "", f"> {t}", "", f"![{pos}](details/{key}.png)", ""])
    with (out/"待人工确认清单.md").open("x", encoding="utf-8") as f:
        f.write("\n".join(lines))
    rel = read(ann/"relations.jsonl")
    csv_file(out/"跨页与阅读顺序.csv", [x for x in rel if x["kind"] not in ("原始行归属", "内嵌保护")])
    stats = read(ann/"statistics.json")
    csv_file(out/"保护分类统计.csv", [
        {"保护类别": kind, "全文": count, **{
            f"第{p['page']}页": p["protected"].get(kind, 0) for p in stats["pages"]}}
        for kind, count in stats["protected"].items()])
    print(len(questions), "questions,", len(done), "unique source crops")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    export(args.pdf, args.root)
