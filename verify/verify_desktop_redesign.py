"""Browser regression checks for the desktop reading workspace.

Start the frontend with `npm run dev -- --host 127.0.0.1`, then run:
    python verify/verify_desktop_redesign.py

All API requests are intercepted. No real keys, translation charges, or backend
storage are involved. Browser profiles and IndexedDB are temporary.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Page, expect, sync_playwright


ROOT = Path(__file__).resolve().parent
URL = os.environ.get("REDESIGN_URL", "http://127.0.0.1:5173")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SHOTS = Path(os.environ.get("REDESIGN_SHOTS", ROOT / "redesign-shots"))
PDF_TRANSLATION = "我们提出了一种注意力机制，用于提高学术文本的翻译准确率。"
MANUAL_TRANSLATION = "本研究通过对照实验评估了模型的泛化能力。"
MANUAL_SOURCE = "This study evaluates model generalization through controlled experiments."
RESULTS: list[dict] = []


def check(name: str, passed: bool, detail: str = "") -> None:
    RESULTS.append({"name": name, "passed": bool(passed), "detail": detail})
    print(f"[{'PASS' if passed else 'FAIL'}] {name}" + (f": {detail}" if detail else ""), flush=True)


def within_viewport(page: Page, locator) -> bool:
    box = locator.bounding_box()
    viewport = page.viewport_size
    return bool(box and viewport and box["x"] >= -1 and box["y"] >= -1
                and box["x"] + box["width"] <= viewport["width"] + 1
                and box["y"] + box["height"] <= viewport["height"] + 1)


def surface_tokens_settled(page: Page) -> bool:
    values = page.evaluate("""() => {
        const probe = document.createElement('span');
        document.body.append(probe);
        const resolveColor = (token) => {
            probe.style.color = 'var(' + token + ')';
            return getComputedStyle(probe).color;
        };
        const surface = resolveColor('--c-surface');
        const navToken = resolveColor('--workspace-nav');
        probe.remove();
        return {
            card: getComputedStyle(document.querySelector('.import-card')).backgroundColor,
            nav: getComputedStyle(document.querySelector('.workspace-nav')).backgroundColor,
            surface, navToken
        };
    }""")

    return values["card"] == values["surface"] and values["nav"] == values["navToken"]


def install_api_mocks(page: Page, requests: list[dict]) -> None:
    cache = {"entries": 0, "max_entries": 1000, "ttl_seconds": 3600, "hits": 0, "misses": 0, "evictions": 0}
    status = {"status": "ok", "version": "1.0.0", "api_key_configured": True,
              "api_key_source": "saved", "model": "deepseek-chat", "base_url": "https://api.deepseek.com",
              "thinking": False, "limits": {"max_selected_chars": 8000, "max_text_chars": 20000,
              "max_context_chars": 2000, "rate_limit_per_minute": 60, "max_output_tokens": 4096}, "cache": cache}
    key_status = {"configured": True, "masked": "sk-******test", "source": "saved", "model": "deepseek-chat",
                  "base_url": "https://api.deepseek.com", "thinking": False, "env_var_available": False,
                  "persisted": True, "persist_available": True, "persist_error": "", "saved_at": None}

    def handle(route) -> None:
        path = urlsplit(route.request.url).path
        if path in ("/api/translate", "/api/translate/stream"):
            payload = json.loads(route.request.post_data or "{}")
            requests.append(payload)
            translation = MANUAL_TRANSLATION if payload.get("source") == "manual" else PDF_TRANSLATION
            response = {"translation": translation, "cached": False, "model": "deepseek-chat",
                        "prompt_version": "academic-v1", "duration_ms": 42, "protected_count": 0,
                        "char_count": len(payload.get("text", "")),
                        "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20, "cached_tokens": 0}}
            if path.endswith("/stream"):
                meta = {k: response[k] for k in ("model", "prompt_version", "cached", "protected_count", "char_count")}
                body = (f"event: meta\ndata: {json.dumps(meta)}\n\n"
                        f"event: chunk\ndata: {json.dumps({'text': translation}, ensure_ascii=False)}\n\n"
                        f"event: done\ndata: {json.dumps(response, ensure_ascii=False)}\n\n")
                route.fulfill(status=200, content_type="text/event-stream", body=body)
                return
            route.fulfill(status=200, content_type="application/json", body=json.dumps(response))
            return
        if path == "/api/status":
            response = status
        elif path == "/api/health":
            response = {"status": "ok", "version": "1.0.0"}
        elif path.startswith("/api/settings/api-key"):
            response = key_status
        elif path.startswith("/api/cache"):
            response = cache
        else:
            route.fulfill(status=404, content_type="application/json", body='{"detail":"Unexpected mock request"}')
            return
        route.fulfill(status=200, content_type="application/json", body=json.dumps(response))

    page.route("**/api/**", handle)


def nav(page: Page, label: str):
    return page.get_by_role("navigation").get_by_role("button", name=re.compile(label)).first


def seed_record(page, database, store, key, value, *, append=False):
    page.evaluate("""([name, storeName, key, value, append]) => new Promise((resolve, reject) => {
        const open = indexedDB.open(name);
        open.onupgradeneeded = () => open.result.createObjectStore(storeName);
        open.onerror = () => reject(open.error);
        open.onsuccess = () => {
          const db = open.result;
          const tx = db.transaction(storeName, 'readwrite');
          const store = tx.objectStore(storeName);
          tx.oncomplete = () => { db.close(); resolve(); };
          tx.onabort = () => { db.close(); reject(tx.error); };
          if (append) {
            const read = store.get(key);
            read.onsuccess = () => store.put([...(read.result ?? []), value], key);
          } else {
            store.put(value, key);
          }
        };
    })""", [database, store, key, value, append])


def seed_legacy_manual_history(page):
    seed_record(page, 'keyval-store', 'keyval', 'academic-translator-history-v1', {
        'id': 'legacy-manual', 'source': 'manual', 'sourceText': MANUAL_SOURCE,
        'translation': MANUAL_TRANSLATION, 'createdAt': 1700000000000,
    }, append=True)


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    page_errors: list[str] = []
    requests: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        context = browser.new_context(viewport={"width": 1400, "height": 900}, color_scheme="light")
        page = context.new_page()
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        install_api_mocks(page, requests)
        try:
            page.goto(URL, wait_until="networkidle", timeout=60000)
            expect(page.get_by_role("navigation")).to_be_visible()
            check("Workspace loads", page.locator("main").count() == 1)
            check("PDF import is available", page.locator('input[type="file"]').count() > 0)
            check("Reader starts without an empty tool panel", page.locator("aside:visible").count() == 0)
            page.screenshot(path=str(SHOTS / "01-home-light.png"))
            research_button = page.get_by_role("button", name="简洁科研", exact=True)
            library_button = page.get_by_role("button", name="温暖书房", exact=True)
            expect(research_button).to_have_attribute("aria-pressed", "true")
            library_button.click()
            expect(page.locator("html")).to_have_attribute("data-appearance", "library")
            expect(library_button).to_have_attribute("aria-pressed", "true")
            expect(research_button).to_have_attribute("aria-pressed", "false")
            page.wait_for_timeout(350)
            check("Appearance switches to warm library", True)
            check("Library accent settles on its warm token", page.locator(".nav-item[aria-current='page']").evaluate("el => getComputedStyle(el).color") == "rgb(148, 103, 69)")
            check("Library surfaces settle on their warm tokens", surface_tokens_settled(page))
            page.screenshot(path=str(SHOTS / "01b-home-library.png"))
            page.reload(wait_until="networkidle")
            expect(page.locator("html")).to_have_attribute("data-appearance", "library")
            check("Appearance preference persists on reload", page.evaluate("localStorage.getItem('academic-translator-appearance')") == "library")
            research_button.click()
            expect(page.locator("html")).to_have_attribute("data-appearance", "research")
            page.wait_for_timeout(350)
            check("Appearance returns to research", True)

            for width, height in [(1400, 900), (1024, 768), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(120)
                check(f"No page overflow at {width}px", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                check(f"Navigation visible at {width}px", within_viewport(page, page.get_by_role("navigation")))
                page.screenshot(path=str(SHOTS / f"02-home-{width}.png"))

            page.set_viewport_size({"width": 1400, "height": 900})
            page.get_by_role("button", name="切换主题", exact=True).click()
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            page.wait_for_timeout(350)
            check("Dark theme switches", True)
            check("Dark card and navigation settle on dark surfaces", surface_tokens_settled(page))
            page.screenshot(path=str(SHOTS / "03-home-dark.png"))
            page.get_by_role("button", name="切换主题", exact=True).click()
            page.wait_for_timeout(350)
            check("Light card and navigation return to light surfaces", surface_tokens_settled(page))

            settings_button = page.get_by_role("button", name="设置", exact=True).first
            settings_button.focus()
            settings_button.click()
            dialog = page.get_by_role("dialog", name="设置", exact=True)
            expect(dialog).to_be_visible()
            check("Settings captures initial keyboard focus", dialog.evaluate("el => el.contains(document.activeElement)"))
            focusables = dialog.locator('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]')
            focusables.last.focus()
            page.keyboard.press("Tab")
            check("Settings traps Tab", dialog.evaluate("el => el.contains(document.activeElement)"))
            focusables.first.focus()
            page.keyboard.press("Shift+Tab")
            check("Settings traps Shift+Tab", dialog.evaluate("el => el.contains(document.activeElement)"))
            page.screenshot(path=str(SHOTS / "04-settings.png"))
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            check("Closing settings restores focus", settings_button.evaluate("el => el === document.activeElement"))

            nav(page, "历史").click()
            expect(page.get_by_role("searchbox")).to_be_visible()
            check("History empty state points to PDF selection", "翻译文献选段后" in page.locator("aside").inner_text())
            page.screenshot(path=str(SHOTS / "05-history-empty.png"))

            for width, height in [(1024, 768), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(120)
                check(f"History panel stays in viewport at {width}px", within_viewport(page, page.locator("aside")))
                page.screenshot(path=str(SHOTS / f"07-history-{width}.png"))
            page.set_viewport_size({"width": 1400, "height": 900})

            seed_legacy_manual_history(page)
            page.reload()
            nav(page, "阅读").click()
            page.locator('input[type="file"]').first.set_input_files(str(ROOT / "sample.pdf"))
            expect(page.locator(".textLayer span").first).to_be_visible(timeout=45000)
            check("Local PDF renders selectable text", page.locator(".textLayer span").count() > 0)
            check("Reader uses the full workspace", page.locator("aside:visible").count() == 0)
            page.screenshot(path=str(SHOTS / "08-pdf-loaded.png"))

            target = None
            for candidate in page.locator(".textLayer span").all()[:80]:
                if len(candidate.inner_text().strip()) >= 15 and within_viewport(page, candidate):
                    target = candidate
                    break
            assert target is not None, "No visible PDF text long enough to select"
            box = target.bounding_box()
            assert box is not None
            y = box["y"] + box["height"] / 2
            page.mouse.move(box["x"] + 2, y)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] - 2, y, steps=16)
            page.mouse.up()
            translate_button = page.get_by_role("button", name="翻译", exact=True)
            expect(translate_button).to_be_visible()
            check("Text selection offers an explicit translate action", bool(page.evaluate("window.getSelection().toString().trim()")))
            check("Selecting PDF text does not send a request", not any(item.get("source") == "pdf" for item in requests))
            page.screenshot(path=str(SHOTS / "09-pdf-selected.png"))
            translate_button.click()
            popup = page.get_by_role("dialog", name="翻译结果", exact=True)
            expect(popup.get_by_text(PDF_TRANSLATION, exact=True)).to_be_visible()
            check("Selection sends the PDF source", any(item.get("source") == "pdf" and item.get("text") for item in requests))
            check("Translation popup stays within viewport", within_viewport(page, popup))
            page.screenshot(path=str(SHOTS / "10-pdf-translation.png"))
            page.keyboard.press("Escape")
            expect(popup).to_have_count(0)

            nav(page, "历史").click()
            expect(page.get_by_role("searchbox")).to_be_visible()
            expect(page.locator("aside").get_by_text(PDF_TRANSLATION, exact=True)).to_be_visible()
            expect(page.locator("aside").get_by_text(MANUAL_TRANSLATION, exact=True).first).to_be_visible()
            check("New PDF translation and legacy manual entry appear in local history", True)
            current_only = page.get_by_role("button", name="仅当前文献", exact=True)
            current_only.click()
            expect(page.locator("aside").get_by_text(PDF_TRANSLATION, exact=True)).to_be_visible()
            expect(page.locator("aside").get_by_text(MANUAL_TRANSLATION, exact=True)).to_have_count(0)
            check("Current document filter excludes manual translations", True)
            current_only.click()
            expect(page.locator("aside").get_by_text(MANUAL_TRANSLATION, exact=True).first).to_be_visible()
            search = page.get_by_role("searchbox")
            search.fill("controlled")
            expect(page.locator("aside").get_by_text(MANUAL_TRANSLATION, exact=True)).to_be_visible()
            expect(page.locator("aside").get_by_text(PDF_TRANSLATION, exact=True)).to_have_count(0)
            check("History search filters by original text", True)
            search.fill("")
            page.locator("aside").get_by_text(PDF_TRANSLATION, exact=True).click()
            expect(popup.get_by_text(PDF_TRANSLATION, exact=True)).to_be_visible()
            check("History entry reopens its translation", True)
            page.screenshot(path=str(SHOTS / "11-history-result.png"))
            check("No unhandled browser errors", not page_errors, " | ".join(page_errors))
        except Exception as error:
            check("Regression sequence completes", False, str(error).splitlines()[0])
            page.screenshot(path=str(SHOTS / "failure.png"))
            print(page.locator("body").inner_text()[:5000], flush=True)
        finally:
            browser.close()

    report = {"url": URL, "passed": sum(item["passed"] for item in RESULTS), "total": len(RESULTS),
              "checks": RESULTS, "page_errors": page_errors, "translation_requests": requests}
    (SHOTS / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{report['passed']}/{report['total']} checks passed. Screenshots: {SHOTS}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
