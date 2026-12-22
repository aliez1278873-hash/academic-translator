"""Exercise the standalone viewer locally in a disposable, offline browser context."""
from pathlib import Path
import sys
import json
from playwright.sync_api import sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from consistency import check
from pdf_source import digest


def inspect_view(path,preview=None):
    errors=[]
    with sync_playwright() as pw:
        opts={} if Path(pw.chromium.executable_path).is_file() else {"channel":"chrome"}
        browser=pw.chromium.launch(**opts,headless=True,args=["--disable-background-networking"])
        ctx=browser.new_context(offline=True,viewport={"width":1500,"height":970})
        pg=ctx.new_page()
        pg.set_default_timeout(5500)
        pg.on("pageerror",lambda e: errors.append(str(e)))
        pg.on("request",lambda q: errors.append("external request") if q.url.startswith(("http:","https:")) else None)
        pg.goto(path.resolve().as_uri())
        q=pg.locator
        if errors:
            raise ValueError(errors[0])
        pg.wait_for_selector(".mark .area")
        pg.evaluate("()=>Promise.all([...document.images].map(x=>x.decode()))")
        cases=[]
        for i in range(1,10):
            q(f"#thumbs [data-page='{i}']").click()
            check(q(".mark").count() and q("#pageNum").inner_text().startswith(f"{i} /"),"missing page")
            q("#pending").click()
            q("dialog img").evaluate("im=>im.decode()")
            q("dialog button").click()
            cases.append(i)
        q("#thumbs [data-page='7']").click()
        q(".mark[data-id=R709] .area").first.click()
        check(q("#panel .entry").count()==4,"caption mapping")
        if preview:
            pg.screenshot(path=str(preview))
        q("[data-tab=index]").click()
        q("#panel input").fill("p7b17")
        q("[data-record=p7b17]").click()
        check(q(".mark.active").get_attribute("data-id")=="R709","reverse")
        q("[data-filter=blue]").click()
        check(q(".gap[data-owner=R714]").count()==1 and "18.3%" in q("#panel").inner_text(),"tail missing")
        q("[data-filter=red]").click()
        check(q(".mark[data-id=R706]").count()==1,"rejection filter")
        q("[data-filter=all]").click()
        for start,end in [("R411","R503"),("R509","R601"),("R614","R701")]:
            pg.evaluate("k=>choose(byId.get(k),true)",start)
            q(f"button[data-link={end}]").first.click()
            check(q(".mark.active").get_attribute("data-id")==end,"cross-page")
        q("[data-tab=review]").click()
        check(q("#panel article").count()==8,"decision count")
        q("#panel article").last.locator("button[data-link=R106]").click()
        check(q(".mark.active").get_attribute("data-id")=="R106","abstract")
        q("[data-tab=stats]").click()
        check(q("#panel tr").count()==11,"totals")
        q("[data-mode=raw]").click()
        check(not q(".mark").count(),"raw labels")
        q("[data-mode=both]").click()
        q("#plus").click()
        check(q(".sheet").count()==2 and q("#ratio").inner_text()=="125%","modes")
        pg.set_viewport_size({"width":400,"height":840})
        pg.wait_for_function("document.documentElement.scrollWidth<=innerWidth")
        check(not errors,"browser error")
        ctx.close()
        browser.close()
    return dict(status="PASS",pages=cases,snapshots=9,network_requests=0,errors=errors,
                cross_links=3,reverse=True,filters=True,abstract=True,sha256=digest(path))


if __name__=="__main__":
    print(json.dumps(inspect_view(Path(sys.argv[1])),ensure_ascii=False))
