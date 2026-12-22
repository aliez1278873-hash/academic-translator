"""T0: observe the packaged reader, without using the reader's normal profile."""
import argparse
import hashlib
import json
import ctypes
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright
from verify_parallel_reader import center_original
from verify_packaged_reading import open_reader


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def collect(pw, pdf, exe, out, replay_from=None, configured_api=False, priority_only=False, target_pages=None, inspect=None):
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        profile = Path(temp)
        save(profile / "window-state.json", {"maximized": True})
        with open_reader(pw, profile, exe=exe, configured_api=configured_api) as page:
            page.evaluate(Path(__file__).with_name("attention_trace.js").read_text("utf-8"))
            if replay_from:
                responses = {}
                for line in replay_from.read_text("utf-8").splitlines():
                    record = json.loads(line)
                    if record.get("output", {}).get("parts"):
                        responses[record["input"]["text"]] = record["output"]["parts"]
                page.evaluate("""responses=>{
                    const fetch = window.fetch.bind(window);
                    window.fixtureSuffix = '';
                    window.fetch = (url, init) => {
                        if (!String(url).endsWith('/translate/layout-block')) return fetch(url, init);
                        const text=JSON.parse(init.body).text;
                        const ids=Array.from(text.matchAll(/\\[\\[F(\\d+)\\]\\]/g),m=>+m[1]);
                        let parts=responses[text] ?? ['相邻页回放', ...ids];
                        if(text.startsWith('MultiHead(')) parts=['MultiHead(',0,') = Concat(head',1,'head',2];
                        if(text.startsWith('where head')) parts=['其中 head',0,' = Attention(',1,window.fixtureSuffix];
                        if(text.startsWith('FFN(')) parts=['FFN(',0,') = max(0',1];
                        return Promise.resolve(new Response(JSON.stringify({parts,engine:'local',model:'T0-fixture',
                            cached:false}),{headers:{'Content-Type':'application/json'}}));
                    };
                }""", responses)
            counter = []
            phase = "opening"
            started = time.monotonic()

            def exchange(req):
                if not req.url.endswith("/translate/layout-block"):
                    return
                response = req.response()
                record = {"phase": phase, "time": time.monotonic()-started, "input": req.post_data_json,
                          "status": response.status if response else None}
                if response:
                    try:
                        record["output"] = response.json()
                    except Exception as exc:
                        record["readError"] = str(exc)
                counter.append(record)
                with (out / "translations.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")

            page.on("requestfinished", exchange)
            request_starts = []
            page.on("request", lambda req: request_starts.append((time.monotonic()-started, req.post_data_json["text"]))
                    if req.url.endswith("/translate/layout-block") else None)
            status = page.evaluate("async()=> (await fetch('/api/status')).json()")
            if configured_api:
                if not status.get("api_key_configured"):
                    raise RuntimeError("Packaged backend did not find the configured API credential")
                page.get_by_role("button", name="设置", exact=True).first.click()
                page.get_by_role("radio", name="DeepSeek API", exact=False).check()
                page.get_by_role("button", name="关闭设置").click()
            page.locator("#open-pdf-input").set_input_files(pdf)
            details = page.evaluate("""()=>({workArea:[screen.availWidth,screen.availHeight],window:[outerWidth,outerHeight],
                viewport:[innerWidth,innerHeight], devicePixelRatio,screenDepth:screen.colorDepth,
                visualScale:visualViewport.scale, agent:navigator.userAgent,
                script:document.querySelector('script[type=module][src]')?.getAttribute('src')})""")
            details.update(sourcePdf=pdf.name, pdfSha256=digest(pdf), executable=str(exe),
                           created=datetime.now(timezone.utc).isoformat(), initialProfile="fresh temporary",
                           selectedEngine="api" if configured_api else "local",
                           translationSource="fixed renderer responses; no engine invoked" if replay_from else "packaged backend",
                           service={key:status.get(key) for key in ("version","local_model","model","prompt_version","local_profile")})
            ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            details["systemDpi"] = ctypes.windll.user32.GetDpiForSystem()
            asset = exe.parent / "resources/backend/frontend" / details["script"].lstrip("/")
            details["bundleSha256"] = digest(asset)
            save(out / "environment.json", details)
            shot_supported = True
            pages = target_pages or ([5, 5, 5] if replay_from or priority_only else [5, 5, 5, 1, 4, 6, 7, 8, 9, 13, 14, 15, 3])
            for index, n in enumerate(pages):
                phase = f"trial-{index+1}" if not target_pages and index < 3 else f"page-{n:02}"
                marker = len(request_starts)
                if replay_from and index:
                    page.evaluate("i=>window.fixtureSuffix='参'.repeat(window.breakPoint - (i===1 ? 1 : 0))",index)
                if not priority_only or index == 0:
                    center_original(page, n)
                    page.get_by_role("button", name="正文翻译", exact=True).click()
                # Wait for every accepted segment on this page, including segments outside the current clip.
                settled = """n=>{
                    const h=document.querySelector('.pdf-page[data-page-number="'+n+'"]')?.parentElement.querySelector('.translation-paper');
                    return h && Array.from(h.querySelectorAll('section')).every(s=>s.querySelector('dialog') || s.querySelector(':scope > button[title]'));
                }"""
                page.wait_for_function(settled, arg=n, timeout=540000)
                paper = page.locator(f'.pdf-page[data-page-number="{n}"]').locator("..").locator(".translation-paper")
                for block_id in paper.locator("section:has(>button[title])").evaluate_all("nodes=>nodes.map(s=>s.dataset.block)"):
                    retry = paper.locator(f'[data-block="{block_id}"] > button[title]')
                    if retry.count():
                        retry.evaluate("button=>button.click()")
                        page.wait_for_timeout(250)
                        page.wait_for_function(settled, arg=n, timeout=180000)
                page.evaluate("()=>document.fonts.ready.then(()=>true)")
                page.wait_for_timeout(1800 if priority_only else 400)
                snap = page.evaluate("n=>attentionBaseline.snapshot(n)", n)
                if configured_api:
                    source_texts = {s["block"]["text"] for s in snap["segments"]}
                    models = {r.get("output", {}).get("engine") for r in counter
                              if r["status"] == 200 and r["input"]["text"] in source_texts}
                    if "local" in models:
                        raise RuntimeError("Actual local fallback detected; this run is not an API baseline")
                snap["requestStartsSinceEntry"] = [v[1] for v in request_starts[marker:]]
                save(out / f"page-{n:02}.json", snap)
                if inspect:
                    inspect(page, n, snap, out)
                if not target_pages and index < 3:
                    assert len(snap["segments"]) >= 3
                    if replay_from and index == 0:
                        # Calibrate in a separate, invisible copy before the idle interval.
                        threshold = page.evaluate("""()=>{const s=[...document.querySelectorAll('.translation-segment')].find(
                            e=>e.querySelector(':scope > div > div')?.textContent.startsWith('其中 head'));
                            const probe=s.cloneNode(true);
                            Object.assign(probe.style,{visibility:'hidden',pointerEvents:'none'});
                            s.parentElement.append(probe);
                            try{
                                const inner=probe.querySelector(':scope > div > div');
                                inner.style.fontSize=Math.max(9,parseFloat(s.style.fontSize)*.9)+'px';
                                const tail=inner.appendChild(document.createTextNode(''));
                                for(let k=1;k<=200;k++){tail.data='参'.repeat(k);
                                    if(inner.offsetHeight>parseFloat(s.style.height)+.5 ||
                                       inner.scrollWidth>parseFloat(s.style.width)+1) return window.breakPoint=k;}
                                throw Error('No threshold within 200 characters');
                            }finally{probe.remove()}
                        }""")
                        save(out / "replay-calibration.json", {"breakPoint":threshold,"unit":"参",
                             "source":"05/06 screenshot fragments, surrounding archived local translations"})
                    if replay_from and index == 2:
                        # Return from a bounded scroll before sampling convergence.
                        page.locator("[data-reader-scroll]").evaluate("e=>{const top=e.scrollTop;e.scrollTop=top+30;e.scrollTop=top}")
                    if priority_only and shot_supported:
                        try:
                            page.screenshot(path=out/f"{phase}-before.png", timeout=4000)
                        except Exception as exc:
                            (out / "desktop-screenshot-status.txt").write_text(str(exc), encoding="utf-8")
                            shot_supported = False
                    before = len(request_starts)
                    trace = page.evaluate("()=>attentionBaseline.observe(5,['MultiHead(', 'where head', 'FFN('],30000)")
                    trace["entry"] = snap
                    trace["sameMountedPage"] = priority_only and index > 0
                    trace["newRequestsWhileStill"] = request_starts[before:]
                    trace["completedResponsesAtEnd"] = len(counter)
                    save(out / f"{phase}.json", trace)
                    if priority_only and shot_supported:
                        page.screenshot(path=out/f"{phase}-after.png", timeout=4000)
                    assert trace["durationMs"] >= 30000 and trace["frames"] >= 30, trace["frames"]
                    print(phase, "frames", trace["frames"], "state snapshots", len(trace["events"]), flush=True)
                if shot_supported and (index == 2 or n != 5):
                    try:
                        page.screenshot(path=out/f"desktop-{n:02}.png", timeout=2500)
                    except Exception as exc:
                        (out / "desktop-screenshot-status.txt").write_text(str(exc), encoding="utf-8")
                        shot_supported = False
                if not priority_only or index == 2:
                    page.get_by_role("button", name="退出对照").click()
                print("captured", phase, len(snap["segments"]), flush=True)
            save(out / "request-starts.json", request_starts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("pdf", "exe", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--replay-from", type=Path, help="also supports three offline, calibrated renderer fixtures")
    parser.add_argument("--configured-api", action="store_true", help="explicitly use the app's configured live API")
    parser.add_argument("--priority-only", action="store_true", help="three idle intervals in the same mounted page 5")
    args = parser.parse_args()
    with sync_playwright() as pw:
        if args.replay_from and args.configured_api:
            parser.error("--configured-api cannot be used for a fixture")
        collect(pw, args.pdf.resolve(), args.exe.resolve(), args.out.resolve(), args.replay_from, args.configured_api, args.priority_only)
