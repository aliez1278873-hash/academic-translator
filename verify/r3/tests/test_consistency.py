"""Exercise the real frozen candidate with freshly hashed temporary copies."""
import argparse
from importlib.util import spec_from_file_location, module_from_spec
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import read
from pdf_source import digest
import validate_source


def swap(x, i=0):
    x[i], x[i+1] = x[i+1], x[i]


def faults():
    def change(key, value):
        return lambda rec: rec.update({key: value})

    def cases(table, key, items):
        for name, action in items:
            yield name, table, key, action
    yield from cases("normalization", "R411", [
        ("互换开头两字符偏移", lambda m: swap(m["to_raw"])),
        ("扩大首字符范围", lambda m: m["to_raw"][0].__setitem__(1, 2)),
        ("重复映射并漏掉原字符", lambda m: m["to_raw"].__setitem__(0, [1, 2])),
        ("删除一个字符映射", lambda m: m["to_raw"].pop(2)),
        ("跨区挪用行偏移", lambda m: m["line_offsets"][0].__setitem__(0,"L05-001")),
        ("规范文本单字错写", lambda m: m.update(normalized="Z"+m["normalized"][1:])),
    ])
    yield from cases("relations", "R411", [
        ("正文跨页误接题注", change("target", "R502")),
        ("正文误接表格", change("target", "R704")),
        ("跨页自环", change("target", "R411")),
        ("段落归属矛盾", change("detail", "P502")),
        ("重复连接", "duplicate"),
        ("断开跨页连接", "remove"),
    ])
    yield "逻辑顺序倒置", "paragraphs", "P411", change("order", 1)
    yield "区域改挂其他段", "regions", "R503", change("paragraph", "P502")
    yield from cases("facts", "F048", [
        ("脚注事实误归表格", change("region", "R704")),
        ("事实跨页错挂", change("page", 6)),
        ("事实错段", change("paragraph", "P706")),
        ("事实百分号丢失", change("values", "39.0% / 18.3")),
        ("事实上下文错位", change("context", "表体")),
        ("事实内容截短", lambda x: x.update(source_text=x["source_text"][:-6])),
    ])


def exercise(base, validator, ann=None):
    original = ann or base/"annotations"
    control = validator.validate(base, original)
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)/"annotations"
        shutil.copytree(original, work)
        for name, table, key, action in faults():
            f = work/(table+".jsonl")
            items = read(original/f.name)
            rec = next(x for x in items if (x["kind"]=="跨页延续" and x["source"]==key
                       if table=="relations" else x["id"]==key))
            if action == "duplicate":
                items.append(rec.copy())
            elif action == "remove":
                items.remove(rec)
            else:
                action(rec)
            f.write_text("".join(json.dumps(x, ensure_ascii=False)+"\n" for x in items), encoding="utf8")
            manifest = read(original/"baseline.json")
            manifest["files"]["annotations/"+f.name] = digest(f)
            (work/"baseline.json").write_text(json.dumps(manifest), encoding="utf8")
            try:
                validator.validate(base, work)
            except ValueError as exc:
                # A file-hash failure does not count as a semantic detection.
                if str(exc) in manifest["files"]:
                    raise
                outcome, reason = "拒绝", str(exc)
            else:
                outcome, reason = "漏检", ""
            results.append(dict(test=name, table=table, record=key, expected="拒绝", actual=outcome,
                                reason=reason, updated_sha256=digest(f)))
            shutil.copyfile(original/f.name, f)
    return dict(validator=digest(Path(validator.__file__)), control=control["status"], cases=results,
                rejected=sum(t["actual"]=="拒绝" for t in results), total=len(results))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("base", type=Path)
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    val = validate_source
    if args.snapshot:
        spec = spec_from_file_location("previous_validator", args.snapshot)
        val = module_from_spec(spec)
        spec.loader.exec_module(val)
    result = exercise(args.base, val)
    if args.output:
        with args.output.open("x", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    print(result["control"], result["rejected"], result["total"])
    print([x["test"] for x in result["cases"] if x["actual"]=="漏检"])
    if not args.snapshot and result["rejected"] != result["total"]:
        sys.exit(1)
