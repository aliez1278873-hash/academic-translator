"""All mutations are on copies of synthetic fixtures inside a new temporary root."""
import argparse
import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_manager as rm


def fixture(root, ident, color):
    pages = list(range(1, 10))
    identity = dict(build={"sha256": "1" * 64}, pdf_sha256="2" * 64, version="fixture", mode="synthetic")
    required = {f"runs/{ident}/p{p}.json": ident for p in pages}
    required[f"runs/{ident}/shot.png"] = ident
    run = rm.start(root, ident, dict(identity, required=required, pages=pages, items=["fixture"]))
    Image.new("RGB", (8, 8), color).save(run / "shot.png")
    for p in pages:
        rm.save(run / f"p{p}.json", {"page": p, "origin": "synthetic", "run_id": ident})
    files = [dict(path=rel, sha256=rm.sha(root / rel), batch=ident, run_id=ident) for rel in required]
    rm.finish(root, ident, dict(identity, status="PASS", engine=None, completed=["fixture"],
                               evidence=files, pages=pages))


def cli(root, *args):
    out = io.StringIO()
    with patch.object(rm, "R3", root), patch.object(sys, "argv", ["run_manager.py", *args]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = rm.main()
        except SystemExit as exc:
            return exc.code, {"status": "REJECTED", "reason": "argument validation"}
    return code, json.loads(out.getvalue())


def replace_manifest(root, **changes):
    # Recompute the temporary manifest seal to test the semantic checks, not only hashes.
    run, seal = rm.paths(root, "sample-A")
    path = run / "manifest.json"
    path.write_text(json.dumps(dict(rm.read(path), **changes)), encoding="utf-8")
    seal.write_text(json.dumps(dict(rm.read(seal), manifest_sha256=rm.sha(path))), encoding="utf-8")


def exercise():
    rows = []
    started = rm.now()
    with tempfile.TemporaryDirectory(prefix="r3-checks-") as tmp:
        temp = Path(tmp)
        original = temp / "untouched"
        fixture(original, "sample-A", "white")
        fixture(original, "sample-B", "blue")
        command = ("audit", "--run-id", "sample-A")
        cases = [
            ("RM00", "正常副本", "PASS", ""),
            ("RM01", "删除必需截图", "INCOMPLETE", "shot.png"),
            ("RM02", "替换为另一批次截图", "FAIL", "evidence hash mismatch"),
            ("RM03", "修改一页 JSON 内容", "FAIL", "evidence hash mismatch"),
            ("RM04", "修改构建指纹", "FAIL", "build mismatch"),
            ("RM05", "重复使用运行编号", "REJECTED", "duplicate run id"),
            ("RM06", "撤掉一页数据及索引项", "INCOMPLETE", "required evidence not indexed"),
            ("RM07", "模拟结果冒充真实模型", "FAIL", "unverified engine or source"),
            ("RM08", "同字节证据跨批次引用", "FAIL", "mixed run"),
            ("RM09", "显式双批对照", "PASS", ""),
            ("RM10", "未指定运行编号", "REJECTED", "argument validation"),
            ("RM11", "改动清单但未重新封存", "FAIL", "manifest hash mismatch"),
            ("RM12", "缺少独立封存索引", "INCOMPLETE", "sample-A.json"),
        ]
        for case, label, expected, reason in cases:
            root = temp / case
            shutil.copytree(original, root)
            run, seal = rm.paths(root, "sample-A")
            rm.check(cli(root, *command)[0] == 0, "bad clean control")
            data = rm.read(run / "manifest.json")
            args = command
            if case == "RM01":
                (run / "shot.png").unlink()
            elif case == "RM02":
                shutil.copyfile(root / "runs/sample-B/shot.png", run / "shot.png")
            elif case == "RM03":
                (run / "p3.json").write_text('{"page":3,"changed":true}', encoding="utf-8")
            elif case == "RM04":
                replace_manifest(root, build={"sha256": "0" * 64})
            elif case == "RM05":
                args = ("record", "--run-id", "sample-A", "--build", str(root), "--baseline", str(root),
                        "--pdf", str(root / "sample.pdf"), "--version", "fixture", "--pages", "9")
            elif case == "RM06":
                (run / "p5.json").unlink()
                replace_manifest(root, evidence=[f for f in data["evidence"] if not f["path"].endswith("p5.json")])
            elif case == "RM07":
                replace_manifest(root, engine="deepseek-flash")
            elif case == "RM08":
                data["evidence"][0]["batch"] = "sample-B"
                replace_manifest(root, evidence=data["evidence"])
            elif case == "RM09":
                args = ("compare", "--run-id", "sample-A", "--run-id", "sample-B")
            elif case == "RM10":
                args = ("audit",)
            elif case == "RM11":
                with (run / "manifest.json").open("a") as stream:
                    stream.write(" ")
            elif case == "RM12":
                seal.unlink()
            code, result = cli(root, *args)
            if case == "RM05":
                rm.check(cli(root, *command)[0] == 0, "duplicate mutated prior run")
            if case == "RM09":
                rm.check([item["run_id"] for item in result["runs"]] == ["sample-A", "sample-B"],
                         "comparison lost identities")
            detail = result.get("reason", "").replace(str(root), "<temporary>").replace("\\", "/")
            ok = result["status"] == expected and reason in detail and (code == 0) == (expected == "PASS")
            rows.append(dict(case=case, label=label, expected=expected, actual=result["status"],
                             exit_code=code, reason=detail, passed=ok))
        rm.check(cli(original, *command)[0] == 0, "untouched fixture changed")
    return dict(status="PASS" if all(row["passed"] for row in rows) else "FAIL",
                started=started, ended=rm.now(), source="synthetic", engine=None, checks=rows)


def test_run_manager():
    rm.check(exercise()["status"] == "PASS", "failure injection mismatch")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = exercise()
    if args.output:
        rm.save(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report["status"] == "PASS" else 1)
