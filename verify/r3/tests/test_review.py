"""Offline Chromium smoke test. Pass an exported index.html or omit it for a tiny synthetic fixture."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_html import generate


def fixture(root):
    from PIL import Image
    src, ann = root / "source", root / "annotations"
    src.mkdir()
    ann.mkdir()
    pages, regions, stats = [], [], []
    for n in range(1, 10):
        img = src / f"p{n}.png"
        Image.new("RGB", (612, 792), "white").save(img)
        pages.append(dict(page=n, width=612, height=792,
                          image_sha256=hashlib.sha256(img.read_bytes()).hexdigest()))
        stats.append(dict(page=n, main=3, language=2, paragraphs=1))
        r = dict(id=f"R{n}01", page=n, boxes=[[107, 98, 502, 123]], raw="abc", text="abc",
                 paragraph="P1" if n < 3 else None, order=1, type="普通正文", translate=True,
                 protect=False, reason="上下文连续", status="AI 语义复核通过", confidence=.99,
                 objects=[f"R{n}01-01"], main=3, language=2)
        regions.extend([r, dict(r, id=f"R{n}01-01", boxes=[[255, 109, 268, 115]], parent=r["id"],
                                type="行内公式", objects=[], translate=False, protect=True,
                                main=0, language=0, raw="</script>", status="待人工确认")])
    def write(path, value):
        line = lambda x: json.dumps(x, ensure_ascii=False)
        path.write_text("\n".join(map(line, value)) if path.suffix == ".jsonl" else line(value), encoding="utf8")

    write(src / "document.json", dict(pages=pages, pdf_sha256="synthetic"))
    write(ann / "regions.jsonl", regions)
    write(ann / "paragraphs.jsonl", [dict(id="P1", regions=["R101", "R201"], pages=[1, 2], text="abc abc")])
    write(ann / "statistics.json", dict(pages=stats, main=27, language=18, paragraphs=8))
    write(ann / "review.json", [dict(id="Q1", regions=["R101-01"], issue="测试", recommendation="测试", impact="测试")])
    return generate(root)


def check_html(path):
    errors, outbound = [], []
    with sync_playwright() as pw:
        opts = {} if Path(pw.chromium.executable_path).is_file() else {"channel": "chrome"}
        browser = pw.chromium.launch(**opts, headless=True, args=["--disable-background-networking"])
        ctx = browser.new_context(offline=True, viewport={"width": 1450, "height": 920})
        pg = ctx.new_page()
        pg.set_default_timeout(5000)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("request", lambda q: outbound.append(q.url) if q.url.startswith(("http:", "https:")) else None)
        pg.goto(path.resolve().as_uri())
        pg.wait_for_selector("#papers .sheet")
        pg.evaluate("() => Promise.all([...document.images].map(im=>im.decode()))")
        loc = pg.locator
        pages = loc("#thumbs button").count()
        assert pages > 0
        for n in range(1, pages + 1):
            loc(f'#thumbs [data-page="{n}"]').click()
            assert loc("#pageNum").inner_text().startswith(f"{n} /")
            assert loc(".mark").count() and loc(".sheet img").evaluate("im=>im.naturalWidth>0")
            assert loc(".area").first.bounding_box()["width"] > 0
        loc("[data-mode=raw]").click()
        assert loc(".sheet.raw").count() == 1 and not loc(".mark").count()
        loc("[data-mode=both]").click()
        assert loc(".sheet").count() == 2
        loc("[data-mode=marks]").click()
        loc("#plus").click()
        assert loc("#ratio").inner_text() == "125%"
        loc("#fit").click()
        assert loc("#ratio").inner_text() == "100%"
        loc("#nested").uncheck()
        assert not loc(".mark.inline").count()
        loc("#nested").check()
        loc("[data-filter=protect]").click()
        assert loc(".mark").count()
        loc("[data-filter=all]").click()
        loc("[data-tab=index]").click()
        rid = loc(".mark").first.get_attribute("data-id")
        loc("input[type=search]").fill(rid)
        loc("#panel .jump").first.click()
        assert rid in loc("#panel h2").inner_text()
        loc("#pending").click()
        checks = loc("#panel article").count()
        if checks:
            loc("#panel article .link").first.click()
            assert loc(".mark.active").count() == 1 and loc("#crop canvas").count()
        loc("[data-tab=stats]").click()
        assert loc("table:first-of-type tr").count() == pages + 2
        loc("[data-filter=all]").click()
        # Verify actual clicks on the protected area and the logical paragraph links.
        nested = pg.evaluate("regions.find(r=>r.parent)?.id")
        if nested:
            loc("[data-tab=index]").click()
            pg.evaluate("id => toPage(byId.get(id).page)", nested)
            loc("input[type=search]").fill(nested)
            loc("#panel .jump").first.click()
            assert nested in loc("#panel h2").inner_text()
            loc(".mark.active .label").click()
        checked = []
        for cross in pg.evaluate("paragraphs.filter(p=>p.pages.length>1)"):
            pg.evaluate("id => choose(byId.get(id),true)", cross["regions"][0])
            last = cross["regions"][-1]
            loc(f'#panel [data-link="{last}"]').first.click()
            assert last in loc("#panel h2").inner_text()
            assert pg.evaluate("page") == cross["pages"][-1]
            checked.append(cross["pages"])
        pg.set_viewport_size({"width": 400, "height": 840})
        pg.wait_for_function("document.body.scrollWidth<=innerWidth")
        assert pg.evaluate("document.querySelector('#scroll').clientHeight>100")
        assert not errors and not outbound, (errors, outbound)
        ctx.close()
        browser.close()
    return dict(pages=pages, modes=3, review_items=checks, checked_cross_page=checked, errors=errors,
                network_requests=len(outbound), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_synthetic(tmp_path):
    check_html(fixture(tmp_path))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(sys.argv[1]) if len(sys.argv) > 1 else fixture(Path(tmp))
        print(json.dumps(check_html(path), ensure_ascii=False))

