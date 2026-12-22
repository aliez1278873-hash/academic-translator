"""Import and verify the reviewed R2 AlexNet bundle. Never walk the source directory.

The allowlist below describes *this evidence format*, not PDF layout or expected
translation content. First inventory a reviewed bundle, then pass its fingerprint
explicitly. All writes are exclusive. A manifest is published only after all files.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image


VERSION = "r3-alexnet-archive-v1"
PAGES = range(1, 10)
STAGES = {
    "live": "historical-live",
    "local": "historical-local",
    "supplement": "historical-live-supplement",
    "retry": "historical-live-retry",
    "cache": "historical-cache",
    "check": "historical-cache-interaction",
    "matrix-local": "historical-local-cache",
}
ORIGINS = {**STAGES, "composite": "historical-summary", "derived": "historical-crop"}


def allowlist():
    for stage in STAGES:
        yield stage, f"{stage}-calls.json", None, "请求结果及拦截记录"
        yield stage, f"{stage}-errors.json", None, "测试运行错误记录"
    for n in PAGES:
        for stage in ("live", "local", "cache"):
            yield stage, f"{stage}-{n}.json", n, "原文块、译文、布局、公式及冲突"
            yield stage, f"{stage}-{n}.png", n, "原文与译文并排截图"
        yield "cache", f"cache-obs{n}.json", n, "静置帧及组件状态"
        yield "check", f"check-p{n}.png", n, "适宽双栏截图"
        yield "check", f"loc-{n}.json", n, "点击定位及文字范围"
        yield "matrix-local", f"full-local-{n}.png", n, "本地译文缓存双栏截图"
        for stage, modes in (
            ("check", ["fit"] + (["z1", "z2"] if n < 9 else []) +
             (["dpr1", "dpr1.25", "dpr2"] if n in (1, 4, 6, 7) else [])),
            ("matrix-local", ["fit", "dpi1", "dpi1.25", "dpi2"] +
             (["zoom1", "zoom2"] if n < 9 else [])),
        ):
            for mode in modes:
                yield stage, f"{stage}-{mode}-p{n}.json", n, "缩放、保护区像素、公式及控件"
    for n in (2, 4, 5, 6, 7):
        yield "supplement", f"supplement-{n}.json", n, "补测后页面快照，含先前结果"
    yield "retry", "retry-4.json", 4, "单段重试后页面快照，含先前结果"
    yield "check", "popup-fit.json", 7, "展开及关闭滚动位置"
    for name in ("popup-fitp7b15.png", "popup-fitp7b17.png"):
        yield "check", name, 7, "表注展开截图"
    for name, n, purpose in [("expr", 7, "表注控件遮挡"), ("sgd", 6, "更新公式及说明"),
                             ("tail", 5, "题注尾行"), ("relu", 3, "公式与连接词")]:
        yield "derived", name + ".png", n, purpose + "局部截图，裁取批次未独立证明"
    yield "composite", "AlexNet-R2-验收报告.html", None, "跨历史阶段综合报告"


# Input families are closed. Unknown fields fail before writing any evidence.
FIELDS = set("""
active aligned changedButtons changes checks counts details disconnected dpr empty eq
events extra frames geom ink inline invalid issues loc match matches maxGap motion ms
n notice obs overflow overlaps page regions saw scale segments sizes warnings window z
action fail forms id doubt h lines number rules w x y kind obstacle region text
availableHeight availableWidth contentHeight contentWidth bg k others rect txt diff
name overlay block display formulaLabels fullText extraHeight font formulas marker role
typesetWidth baseline exclude label members base bold math size str available canvas
canvasResizes component cut folded height inViewport instance measurementNode scrollWidth
width after closed top visible time len mode engine blocked model cached status code fallback
""".split())
SECRET = re.compile(
    r"(?i)\b(?:bearer\s+\S+|sk-[\w-]{12,}|(?:api[_-]?key|authorization|cookie|password|"
    r"access_token|client_secret)\s*[:=]|[a-z]:[\\/]|file://|[\w.+-]+@[\w.-]+\.[a-z]{2,})"
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sanitize(value):
    if isinstance(value, dict):
        require(set(value) <= FIELDS | {"head"}, "未知 JSON 字段，拒绝导入")
        # Do not carry request previews. Their hashes allow historical joins.
        clean = {k: sanitize(v) for k, v in value.items() if k != "head"}
        if "head" in value:
            clean["head_sha256"] = sha(value["head"].encode("utf-8"))
        return clean
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        require(not SECRET.search(value), "疑似敏感文本，拒绝导入")
    return value


def transform(name: str, data: bytes, page: int | None):
    if name.endswith(".json"):
        obj = json.loads(data.decode("utf-8-sig"))
        if isinstance(obj, dict):
            require(obj.get("page", obj.get("n", page)) == page, f"页码冲突 {name}")
        return encode(sanitize(obj)), "json-allowlist-v1"
    if name.endswith(".png"):
        with Image.open(io.BytesIO(data), formats=("PNG",)) as im:
            im.verify()
            require(not im.info, f"PNG 含元数据 {name}")
    else:
        from bs4 import BeautifulSoup

        doc = BeautifulSoup(data.decode("utf-8"), "html.parser")
        require(not SECRET.search(doc.get_text()), "报告存在疑似敏感文本")
        require(not doc.select("iframe,link,base,embed,object,form"), "报告含外部对象")
        scripts = [s.get_text() for s in doc.select("script")]
        require(scripts == ["document.querySelectorAll('.scroll img').forEach(i=>i.addEventListener("
                            "'click',()=>i.classList.toggle('big')))"], "报告脚本不符合复核版本")
        for node in doc.find_all():
            require(not any(a.startswith("on") for a in node.attrs), "HTML 事件属性")
            require(node.get("href", "#").startswith("#"), "报告包含外部链接")
            if node.has_attr("src"):
                require(node.name == "img" and node["src"].startswith("data:image/webp;base64,"),
                        "报告包含外部资源")
        require(len(doc.select("img")) == 19, "内嵌截图缺失")
    return data, "reviewed-byte-copy"


def checked(root: Path, name: str) -> Path:
    file = root / name
    require(not file.is_symlink() and not file.is_junction()
            and file.resolve().is_relative_to(root.resolve()), f"链接或越界 {name}")
    return file


def fingerprint(files) -> str:
    return sha(encode(sorted((row["source_name"], row["source_sha256"]) for row in files)))


def inventory(source: Path):
    require(source.is_dir() and not source.is_symlink() and not source.is_junction(), "来源目录无效")
    require(not any(p.lower() in {"profile-local", "profile-live"} for p in source.parts), "禁止读取用户目录")
    for stage, name, page, purpose in allowlist():
        data = checked(source, name).read_bytes()
        output, action = transform(name, data, page)
        folder = "screenshots" if name.endswith(".png") else "historical"
        yield dict(source_name=name, source_batch=stage, origin=ORIGINS[stage], page=page,
                   purpose=purpose, path=f"{folder}/{stage}/{name}", source_size=len(data),
                   source_sha256=sha(data), sha256=sha(output), transform=action,
                   size=len(output)), output


def check_embedded(baseline: Path):
    """Check which historical images the composite report actually presents."""
    from bs4 import BeautifulSoup

    html = checked(baseline, "historical/composite/AlexNet-R2-验收报告.html")
    pics = BeautifulSoup(html.read_bytes().decode("utf-8"), "html.parser").find_all("img")
    names = ["derived/expr.png"]
    for n in PAGES:
        names += [f"check/check-p{n}.png", f"matrix-local/full-local-{n}.png"]
    for img, name in zip(pics, names, strict=True):
        raw = base64.b64decode(img["src"].split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(raw), formats=("WEBP",)) as webp, \
                Image.open(checked(baseline, f"screenshots/{name}"), formats=("PNG",)) as png:
            require(webp.size == png.size and webp.convert("RGB").tobytes() == png.convert("RGB").tobytes(),
                    "历史报告内嵌图像不匹配 " + name)
    return names


def verify(baseline: Path, source: Path | None = None) -> dict:
    """Verify a complete archive offline. Optionally rederive every file from source."""
    manifest = json.loads(checked(baseline, "manifest.json").read_text(encoding="utf-8"))
    require(manifest["version"] == VERSION, "归档版本不符")
    rows = manifest["files"]
    require(fingerprint(rows) == manifest["source_inventory_sha256"], "来源指纹不符")
    for row, spec in zip(rows, allowlist(), strict=True):
        stage, name, page, purpose = spec
        folder = "screenshots" if name.endswith(".png") else "historical"
        rel = f"{folder}/{stage}/{name}"
        require((row["source_batch"], row["source_name"], row["page"], row["purpose"],
                 row["origin"], row["path"]) == (*spec, ORIGINS[stage], rel), f"来源冲突 {name}")
        path = checked(baseline, rel)
        require(path.stat().st_size == row["size"] and digest(path) == row["sha256"], f"文件不符 {name}")
        if name.endswith(".json"):
            require(row["transform"] == "json-allowlist-v1", f"转换类型不匹配 {name}")
        else:
            require(row["transform"] == "reviewed-byte-copy" and row["sha256"] == row["source_sha256"]
                    and row["size"] == row["source_size"], f"非原样副本 {name}")
    if source is not None:
        require(rows == [row for row, _ in inventory(source)], "与历史原始输入不一致")
        require(check_embedded(baseline) == manifest["embedded_images"], "报告关联图像不匹配")
    return manifest


def archive(args):
    started = datetime.now(timezone.utc)
    items = list(inventory(args.source))
    rows = [row for row, _ in items]
    approved = fingerprint(rows)
    if args.command == "inventory":
        return print(len(rows), approved)
    require(args.approved_sha256 == approved, "原始证据与已检查清单不一致")
    build = args.build / "hashes.json"
    hashes = json.loads(build.read_text(encoding="utf-8-sig"))
    require(hashes and any(k.lower().endswith(".exe") for k in hashes), "应用构建清单无效")
    for name, expected in hashes.items():
        require(digest(checked(args.build, name)) == expected, f"构建文件不符 {name}")
    target = args.baseline
    target.mkdir(parents=True, exist_ok=True)
    require(not target.is_symlink() and not target.is_junction(), "目标不能为链接")
    require(not any((target / p).exists() for p in ("manifest.json", "historical", "screenshots")),
            "证据目录已存在，拒绝覆盖")
    for folder in ("historical", "screenshots"):
        (target / folder).mkdir(exist_ok=False)
    for row, content in items:
        dest = checked(target, row["path"])
        dest.parent.mkdir(exist_ok=True)
        with dest.open("xb") as out:
            out.write(content)
    require(rows == [row for row, _ in inventory(args.source)], "导入期间源文件发生变化")
    manifest = dict(version=VERSION, source_collection=args.source.name,
                    source_inventory_sha256=approved, pdf_sha256=digest(args.pdf),
                    build_sha256=digest(build), build_file_count=len(hashes),
                    embedded_images=check_embedded(target),
                    provenance="R2 build and paper checked at import. Original runs have no signed build binding.",
                    import_started_utc=started.isoformat(),
                    import_finished_utc=datetime.now(timezone.utc).isoformat(),
                    importer_sha256=digest(Path(__file__)), files=rows)
    with (target / "manifest.json").open("xb") as out:
        out.write(encode(manifest))
    print("Archived", len(verify(target)["files"]), approved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command", required=True)
    for command in ("inventory", "import", "verify"):
        sub = modes.add_parser(command)
        sub.add_argument("--source", type=Path, required=command != "verify")
        if command != "inventory":
            sub.add_argument("--baseline", type=Path, required=True)
        if command == "import":
            sub.add_argument("--build", type=Path, required=True)
            sub.add_argument("--pdf", type=Path, required=True)
            sub.add_argument("--approved-sha256", required=True)
    args = parser.parse_args()
    if args.command == "verify":
        print("Verified", len(verify(args.baseline, args.source)["files"]))
    else:
        archive(args)
