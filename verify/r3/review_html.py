"""Package the independent source review. The resulting file has no runtime dependencies."""
import argparse
import base64
import hashlib
import json
from pathlib import Path


def read(path):
    with path.open(encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()] if path.suffix == ".jsonl" else json.load(f)


def render(root, ann=None, trace=None):
    src, ann = root / "source", ann or root / "annotations"
    doc = read(src / "document.json")
    pages = doc["pages"]
    numbers = [p["page"] for p in pages]
    if numbers != list(range(1, len(pages) + 1)) or not pages:
        raise ValueError("Invalid source page sequence")
    for p in pages:
        png = (src / f"p{p['page']}.png").read_bytes()
        if hashlib.sha256(png).hexdigest() != p["image_sha256"]:
            raise ValueError(f"Source image hash mismatch on page {p['page']}")
        p["image"] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    data = {k: read(ann / f"{k}.jsonl") for k in ("regions", "paragraphs")}
    data.update({k: read(ann / f"{k}.json") for k in ("review", "statistics")})
    data.update(pages=pages, sha=doc["pdf_sha256"], name=root.name)
    if [p["page"] for p in data["statistics"]["pages"]] != numbers:
        raise ValueError("Statistics page mismatch")
    regions = {r["id"] for r in data["regions"]}
    if len(regions) != len(data["regions"]) or {r["page"] for r in data["regions"]} != set(numbers):
        raise ValueError("Duplicate region ID or missing page")
    for entry in data["paragraphs"] + data["review"]:
        if not entry["regions"] or set(entry["regions"]) - regions:
            raise ValueError(f"Invalid review links for {entry['id']}")
    template = Path(__file__).with_name("templates") / "review.html"
    # PDF text is untrusted. Preserve the inert JSON script boundary.
    markup = template.read_text(encoding="utf-8")
    if trace is not None:
        data["trace"] = trace
        for p in pages:
            image = root / "screenshots" / trace["batch"] / (trace["batch"]+"-"+str(p["page"])+".png")
            p["snapshot"]="data:image/png;base64,"+base64.b64encode(image.read_bytes()).decode("ascii")
        # Keep previously frozen exports reproducible with the original template.
        if markup.count("toPage(1);") != 1:
            raise ValueError("review initialization changed")
        extension = template.with_name("trace.js").read_text(encoding="utf-8")
        markup=markup.replace("toPage(1);",extension).replace("const color=", "let color=")
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return markup.replace("__PAPER_DATA__", raw).encode()


def generate(root):
    html = render(root)
    dst = root / "review" / "index.html"
    dst.parent.mkdir(exist_ok=True)
    if dst.exists() and dst.read_bytes() == html:
        return dst
    with dst.open("xb") as f:
        f.write(html)
    return dst


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(generate(parser.parse_args().root))
