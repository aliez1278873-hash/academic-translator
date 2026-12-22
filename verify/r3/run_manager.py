"""Offline R3 evidence checks. A PASS here certifies evidence, not translation quality."""
import argparse
import hashlib
import json
import platform
import re
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
R3 = REPO / "run-tmp/R3"
FORMAT = "r3-evidence-1"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(file):
    return json.loads(file.read_text("utf-8-sig"))


def save(file, obj):
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def reason(exc):
    # Do not publish a user profile path, a URL or the input content in error reports.
    if isinstance(exc, OSError) and exc.filename:
        return f"{type(exc).__name__}: {Path(exc.filename).name}"
    if isinstance(exc, (ValueError, FileNotFoundError, KeyError, FileExistsError)):
        return re.sub(r"(?i)(?:[a-z]:[\\/]|https?://)\S+", "<redacted>", str(exc))[:180]
    return type(exc).__name__


def within(root, name):
    """Reject aliases, user profile paths, junctions and escapes before reading."""
    parts = name.replace("\\", "/").split("/")
    path = root
    for part in parts:
        check(part not in ("", ".", "..") and ":" not in part and part == part.rstrip(". ")
              and part.lower() not in ("profile-live", "profile-local"), "unsafe relative path")
        path /= part
        check(not path.is_symlink() and not path.is_junction(), "linked evidence")
    return path


def verify_build(build):
    hashes = build / "hashes.json"
    entries = read(hashes)
    check(entries and any(k.endswith(".exe") for k in entries), "empty application build")
    for rel, digest in entries.items():
        check(sha(within(build, rel)) == digest, f"build file mismatch: {rel}")
    components = {k.replace("\\", "/"): v for k, v in entries.items()
                  if k.endswith((".exe", ".asar", "index.html", ".js", ".css"))}
    return {"sha256": sha(hashes), "files": len(entries), "components": components,
            "application_launched": False}


def environment():
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=REPO)

    status = git("status", "--porcelain=v1", "-z", "--untracked-files=all")
    scripts = {p.relative_to(HERE).as_posix(): sha(p) for p in sorted(HERE.rglob("*"))
               if p.is_file() and p.suffix in (".py", ".js", ".mjs", ".css", ".html")}
    return {
        "commit": git("rev-parse", "HEAD").decode().strip(),
        "branch": git("branch", "--show-current").decode().strip(),
        "dirty": bool(status), "status_sha256": hashlib.sha256(status).hexdigest(),
        "tracked_changed": bool(git("diff", "--no-ext-diff", "--name-only", "HEAD")),
        "untracked_count": sum(row.startswith(b"?? ") for row in status.split(b"\0")),
        "tracked_diff_sha256": hashlib.sha256(git("diff", "--no-ext-diff", "--no-textconv", "HEAD")).hexdigest(),
        "scripts": scripts, "python": platform.python_version(), "os": platform.platform(),
        "packages": {p: version(p) for p in ("pypdf", "pdfminer.six", "Pillow", "playwright")},
    }


def paths(root, ident):
    check(bool(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,95}", ident)), "invalid run id")
    return within(root, "runs/" + ident), within(root, f"seals/{ident}.json")


def start(root, ident, expected):
    run, seal = paths(root, ident)
    if seal.exists() or run.exists():
        raise FileExistsError("duplicate run id")
    run.mkdir(parents=True, exist_ok=False)
    save(run / "expected.json", dict(expected, run_id=ident, schema=FORMAT, started=now()))
    return run


def finish(root, ident, manifest):
    run, seal = paths(root, ident)
    save(run / "manifest.json", dict(manifest, run_id=ident, schema=FORMAT, ended=now()))
    save(seal, {"run_id": ident, "expected_sha256": sha(run / "expected.json"),
                "manifest_sha256": sha(run / "manifest.json")})


def validate(root, ident, build=None):
    run, seal = paths(root, ident)
    stamp = read(seal)
    check(stamp["run_id"] == ident, "seal identity mismatch")
    data = []
    for key in ("expected", "manifest"):
        file = run / (key + ".json")
        check(sha(file) == stamp[key + "_sha256"], key + " hash mismatch")
        obj = read(file)
        check(obj["run_id"] == ident and obj["schema"] == FORMAT, key + " identity mismatch")
        data.append(obj)
    expected, actual = data
    if actual["status"] != "PASS":
        return {"status": actual["status"], "reason": actual["reason"]}
    for key in ("build", "pdf_sha256", "version", "mode"):
        check(actual[key] == expected[key], f"{key} mismatch")
    # This collector never runs a model. A historical live call belongs to its own batch.
    check(actual["mode"] in ("offline-baseline", "synthetic") and actual["engine"] is None,
          "unverified engine or source")
    if build:
        check(verify_build(build) == actual["build"], "build mismatch")
    if expected["items"] != actual["completed"] or expected["pages"] != actual["pages"]:
        raise FileNotFoundError("incomplete cases or pages")
    required = expected["required"]
    files = actual["evidence"]
    check(required and files and len({f["path"].casefold() for f in files}) == len(files),
          "empty or duplicate evidence")
    if not set(required).issubset(f["path"] for f in files):
        raise FileNotFoundError("required evidence not indexed")
    check(len(files) == len(required), "unexpected evidence")
    for item in files:
        name = item["path"]
        check(item["run_id"] == ident, "foreign run")
        if name.startswith("runs/"):
            check(name.startswith(f"runs/{ident}/") and item["batch"] == ident, "mixed run")
        else:
            check(name.startswith(expected["baseline"] + "/") and item["batch"] in expected["imports"],
                  "undeclared historical batch")
        check(item["batch"] == required[name], "source batch mismatch")
        check(sha(within(root, name)) == item["sha256"], "evidence hash mismatch: " + name)
    return {"status": "PASS", "scope": actual["mode"], "engine": None, "files": len(files),
            "build_sha256": actual["build"]["sha256"], "pdf_sha256": actual["pdf_sha256"],
            "version": actual["version"], "pages": actual["pages"], "items": actual["completed"],
            "imports": expected.get("imports", []), "commit": expected.get("environment", {}).get("commit")}


def audit(root, ident, build=None):
    try:
        result = validate(root, ident, build)
    except (FileNotFoundError, KeyError) as exc:
        result = {"status": "INCOMPLETE", "reason": reason(exc)}
    except (ValueError, TypeError, OSError, AttributeError) as exc:
        result = {"status": "FAIL", "reason": reason(exc)}
    return dict(result, run_id=ident)


def compare(root, ids):
    check(len(set(ids)) == len(ids) >= 2, "specify two or more distinct run ids")
    rows = [audit(root, i) for i in ids]
    return {"status": "PASS" if all(row["status"] == "PASS" for row in rows) else "FAIL",
            "scope": "separate evidence audits only", "runs": rows}


def baseline_files(base, expected):
    import evidence
    from review_html import render
    archived = evidence.verify(base)
    candidate = read(base / "annotations/baseline.json")
    source = read(base / "source/document.json")
    for doc in (archived, candidate, source):
        check(doc["pdf_sha256"] == expected["pdf_sha256"], "baseline PDF mismatch")
    check(archived["build_sha256"] == expected["build"]["sha256"], "archive build mismatch")
    check(candidate["version"] == expected["version"], "annotation version mismatch")
    check((base / "review/index.html").read_bytes() == render(base),
          "review does not match the frozen source and annotations")
    pages = expected["pages"]
    if [r["page"] for r in source["pages"]] != pages:
        raise FileNotFoundError("source pages incomplete")
    with (base / "annotations/regions.jsonl").open(encoding="utf-8-sig") as stream:
        if sorted({json.loads(line)["page"] for line in stream if line.strip()}) != pages:
            raise FileNotFoundError("annotated pages incomplete")
    for row in source["pages"]:
        p = row["page"]
        check(read(base / f"source/p{p}.json")["page"] == p and
              sha(base / f"source/p{p}.png") == row["image_sha256"], f"source p{p} mismatch")
    for e in archived["files"]:
        yield e["path"], e["source_batch"], e["sha256"]
    for name, digest in candidate["files"].items():
        check(name.startswith(("source/", "annotations/")), "unexpected annotation file")
        yield name, candidate["version"], digest
    for name, batch in [("manifest.json", "archive-index"), ("annotations/baseline.json", candidate["version"]),
                        ("review/index.html", candidate["version"])]:
        yield name, batch, sha(base / name)


def check_candidate(case, base, expected):
    """Re-run the source and browser checks against the bound, local candidate."""
    html = base / "review/index.html"
    script, target = {"source-check": ("validate_source.py", base),
                      "html-check": ("tests/test_review.py", html)}[case]
    started = now()
    result, code = {}, None
    try:
        if not (HERE / script).is_file() or not target.exists():
            raise FileNotFoundError(f"missing input or validator for {case}")
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / script), str(target)],
                              capture_output=True, timeout=180)
        code = proc.returncode
        # Browser tracebacks can contain local profile paths and paper text.
        if code:
            tags = re.findall(rb"^(?:[\w.]+\.)?(\w+(?:Error|Exception)):", proc.stderr, re.M)
            label = tags[-1].decode("ascii") if tags else "nonzero exit"
            raise ValueError(f"{case} exited {code} ({label})")
        report = json.loads(proc.stdout)
        check(isinstance(report, dict), f"{case} missing JSON report")
        if case == "source-check":
            check(report.get("status") == "PASS", "source validation failed")
        else:
            stats = read(base / "annotations/statistics.json")
            check(report.get("status", "PASS") == "PASS" and report.get("errors") == []
                  and report.get("network_requests") == 0 and report.get("modes") == 3
                  and report.get("pages") == len(expected["pages"])
                  and report.get("review_items") == stats["review_items"]
                  and len(report["checked_cross_page"]) == stats["cross"]
                  and report.get("sha256") == expected["input_sha256"]["review/index.html"],
                  "browser check incomplete or page hash mismatch")
        result.update(report, status="PASS")
    except Exception as exc:
        state = "INCOMPLETE" if isinstance(exc, (FileNotFoundError, KeyError)) else "FAIL"
        result.update(status=state, reason=reason(exc))
    result.update(started=started, ended=now(), validator=script, exit_code=code)
    return result


def record(args):
    """Bind explicitly selected pre-existing inputs to one new, offline verification."""
    from pypdf import PdfReader
    if args.run_id and any(p.exists() for p in paths(R3, args.run_id)):
        raise FileExistsError("duplicate run id")
    info = environment()
    ident = args.run_id or f"R3-{datetime.now():%Y%m%d-%H%M%S}-{info['commit'][:8]}-{secrets.token_hex(4)}"
    base = args.baseline.resolve()
    name = base.relative_to(R3 / "baseline").as_posix()
    prefix = f"baseline/{name}"
    pages = list(range(1, args.pages + 1))
    check(pages and "/" not in name and name != ".", "invalid document or page count")
    identity = dict(build=verify_build(args.build), pdf_sha256=sha(args.pdf),
                    version=args.version, mode="offline-baseline")
    test_file = f"runs/{ident}/tests/run-management.json"
    required = {f"{prefix}/source/p{n}.{ext}": args.version for n in pages for ext in ("png", "json")}
    required.update({prefix + "/" + f: args.version for f in ("annotations/baseline.json",
                     "annotations/regions.jsonl", "source/document.json", "review/index.html")})
    required[prefix + "/manifest.json"] = "archive-index"
    required[test_file] = ident
    checks = ["source-check", "html-check"]
    for case in checks:
        required[f"runs/{ident}/tests/{case}.json"] = ident
    # Freeze each existing artifact index before any test. Do not flatten the R2 batches.
    inputs = {}
    for index in ("manifest.json", "annotations/baseline.json", "review/index.html"):
        path = within(base, index)
        if not path.is_file():
            continue
        inputs[index] = sha(path)
        if index == "manifest.json":
            for row in read(path)["files"]:
                required[prefix + "/" + row["path"]] = row["source_batch"]
        if index == "annotations/baseline.json":
            for rel in read(path)["files"]:
                required[prefix + "/" + rel] = args.version
    tests = [f"RM{i:02}" for i in range(13)]
    expected = dict(identity, environment=info, baseline=prefix, pages=pages, required=required,
                    items=[*tests, *checks, "archive-and-annotations"], input_sha256=inputs,
                    imports=sorted(set(required.values()) - {ident}))
    run = start(R3, ident, expected)
    actual = dict(identity, engine=None, status="PASS", reason=None, completed=[], pages=[], evidence=[])
    try:
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "tests/test_run_manager.py"),
                               "--output", str(R3 / test_file)], capture_output=True)
        check(proc.returncode == 0 or (R3 / test_file).is_file(), "management tests produced no report")
        result = read(R3 / test_file)
        actual["evidence"].append(dict(path=test_file, run_id=ident, batch=ident, sha256=sha(R3 / test_file)))
        check(proc.returncode == 0 and result["status"] == "PASS", "management tests failed")
        check(result["source"] == "synthetic" and result["engine"] is None, "invalid test provenance")
        actual["completed"] = [row["case"] for row in result["checks"] if row["passed"] is True]
        if actual["completed"] != tests:
            raise FileNotFoundError("management test coverage incomplete")
        check(len(PdfReader(args.pdf).pages) == args.pages, "wrong PDF page count")
        failed = []
        for case in checks:
            rel = f"runs/{ident}/tests/{case}.json"
            result = check_candidate(case, base, expected)
            save(R3 / rel, result)
            actual["evidence"].append(dict(path=rel, run_id=ident, batch=ident, sha256=sha(R3 / rel)))
            if result["status"] == "PASS":
                actual["completed"].append(case)
            else:
                failed.append(result)
        if failed:
            error = ValueError if any(r["status"] == "FAIL" for r in failed) else FileNotFoundError
            raise error(", ".join(r["reason"] for r in failed))
        for rel, batch, digest in baseline_files(base, expected):
            if rel in inputs:
                check(inputs[rel] == digest, "input index changed during verification")
            check(sha(within(base, rel)) == digest, "input hash mismatch: " + rel)
            actual["evidence"].append(dict(path=prefix + "/" + rel, run_id=ident, batch=batch, sha256=digest))
        if not required.keys() <= {e["path"] for e in actual["evidence"]}:
            raise FileNotFoundError("incomplete indexed baseline")
        check(all(required.get(e["path"]) == e["batch"] for e in actual["evidence"]),
              "unexpected source batch")
        actual["completed"].append("archive-and-annotations")
        actual["pages"] = pages
    except Exception as exc:
        actual["status"] = "INCOMPLETE" if isinstance(exc, (KeyError, FileNotFoundError)) else "FAIL"
        actual["reason"] = reason(exc)
    finish(R3, ident, actual)
    return audit(R3, ident, args.build)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    create = subs.add_parser("record", help="verify already archived material and an independent candidate")
    create.add_argument("--build", required=True, type=Path)
    create.add_argument("--pdf", required=True, type=Path)
    create.add_argument("--baseline", required=True, type=Path)
    create.add_argument("--version", required=True)
    create.add_argument("--pages", required=True, type=int)
    create.add_argument("--run-id")
    inspect = subs.add_parser("audit")
    inspect.add_argument("--run-id", required=True)
    inspect.add_argument("--build", type=Path)
    subs.add_parser("compare").add_argument("--run-id", required=True, action="append")
    args = parser.parse_args()
    try:
        if args.cmd == "record":
            result = record(args)
        elif args.cmd == "audit":
            result = audit(R3, args.run_id, args.build)
        else:
            result = compare(R3, args.run_id)
    except FileExistsError as exc:
        result = {"status": "REJECTED", "reason": reason(exc)}
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        result = {"status": "FAIL", "reason": reason(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
