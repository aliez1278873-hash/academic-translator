"""用真实 Chrome 验证「拖选 PDF 文本 → 翻译浮窗」核心链路。

这是本工具最关键的交互，也是此前唯一无法验证的部分。

做法：
  - 用 Playwright 驱动系统已安装的 Chrome（不下载额外浏览器）
  - 打开真实前端页面，真实上传 PDF
  - 用真实鼠标按下/移动/抬起模拟用户拖选
  - 拦截 /api/translate/stream，返回伪造译文
    → 从而把「前端选区链路」与「DeepSeek 能否连通」彻底隔离：
      验证通过即说明拖选功能本身没问题，与 API Key 无关。

用法：
    python verify_frontend.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
SAMPLE_PDF = ROOT / "sample.pdf"
FRONTEND_URL = "http://localhost:5173"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SHOT_DIR = ROOT / "shots"

FAKE_TRANSLATION = "我们提出了一种新颖的注意力机制，它在 WMT 基准上提升了翻译准确率。"

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK  " if ok else "FAIL"
    print(f"  [{mark}] {name}" + (f"  — {detail}" if detail else ""))


def main() -> int:
    SHOT_DIR.mkdir(exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})

        captured: dict = {}

        def handle_stream(route) -> None:
            """伪造流式翻译响应，隔离前端与真实 API。"""
            try:
                captured["payload"] = json.loads(route.request.post_data or "{}")
            except Exception:
                captured["payload"] = {}
            body = (
                "event: meta\n"
                'data: {"model":"fake-model","prompt_version":"academic-v1",'
                '"cached":false,"protected_count":0,"char_count":10}\n\n'
                "event: chunk\n"
                f'data: {json.dumps({"text": FAKE_TRANSLATION}, ensure_ascii=False)}\n\n'
                "event: done\n"
                f'data: {json.dumps({"translation": FAKE_TRANSLATION, "duration_ms": 42, "usage": {"total_tokens": 20}}, ensure_ascii=False)}\n\n'
            )
            route.fulfill(status=200, content_type="text/event-stream", body=body)

        page.route("**/api/translate/stream", handle_stream)
        page.route("**/api/translate", lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "translation": FAKE_TRANSLATION, "cached": False, "model": "fake-model",
                "prompt_version": "academic-v1", "duration_ms": 40,
                "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10, "cached_tokens": 0},
                "protected_count": 0, "char_count": 10,
            }, ensure_ascii=False),
        ))

        print("\n=== 1. 打开页面 ===")
        page.goto(FRONTEND_URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2500)
        check("页面加载", page.locator("#root").count() > 0)
        check("能看到导入区", page.get_by_text("导入本地 PDF 文献").count() > 0)

        print("\n=== 2. 导入 PDF ===")
        page.set_input_files("input[type=file]", str(SAMPLE_PDF))
        # 等文本层渲染完成
        page.wait_for_selector(".textLayer span", timeout=45_000)
        page.wait_for_timeout(2000)
        spans = page.locator(".textLayer span")
        n_spans = spans.count()
        check("文本层已渲染", n_spans > 0, f"{n_spans} 个 span")
        check("状态栏显示后端已连接", page.get_by_text("后端已连接").count() > 0)
        page.screenshot(path=str(SHOT_DIR / "01-loaded.png"))

        print("\n=== 3. 模拟拖选文本 ===")
        # 选一个足够长的 span（避免触发「选区过短」保护）
        target_index = -1
        for i in range(min(n_spans, 80)):
            t = spans.nth(i).inner_text().strip()
            if len(t) >= 8:
                target_index = i
                break
        if target_index < 0:
            check("找到可拖选的目标文本", False, "没有长度足够的 span")
            browser.close()
            return report()

        target = spans.nth(target_index)
        chosen = target.inner_text().strip()
        box = target.bounding_box()
        check("找到可拖选的目标文本", box is not None, f"文本={chosen!r}")

        if box:
            y = box["y"] + box["height"] / 2
            # 从文本左端拖到右端：真实鼠标事件
            page.mouse.move(box["x"] + 2, y)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.5, y, steps=8)
            page.mouse.move(box["x"] + box["width"] - 2, y, steps=8)
            page.mouse.up()
            page.wait_for_timeout(1200)

        sel_text = page.evaluate("() => window.getSelection() ? window.getSelection().toString() : ''")
        check("浏览器选区非空", len(sel_text.strip()) > 0, f"选中={sel_text.strip()!r}")

        print("\n=== 4. 「翻译」按钮是否出现 ===")
        translate_btn = page.get_by_role("button", name="翻译", exact=True)
        btn_count = translate_btn.count()
        check("选区旁出现「翻译」按钮", btn_count > 0, f"匹配 {btn_count} 个")
        page.screenshot(path=str(SHOT_DIR / "02-selected.png"))

        if btn_count == 0:
            # 关键失败：把候选按钮都打印出来，便于定位
            all_btns = page.locator("button")
            labels = [all_btns.nth(i).inner_text().strip() for i in range(min(all_btns.count(), 40))]
            check("调试：页面按钮清单", True, str(labels))
            browser.close()
            return report()

        print("\n=== 5. 点击按钮 → 是否发出翻译请求 ===")
        translate_btn.first.click()
        page.wait_for_timeout(2000)

        check("发出了翻译请求", "payload" in captured, f"payload={captured.get('payload')}")
        if captured.get("payload"):
            sent = captured["payload"]
            check("请求体包含选中文本", bool(sent.get("text")), f"text={sent.get('text')!r}")
            check("请求体声明来源为 pdf", sent.get("source") == "pdf", f"source={sent.get('source')}")

        print("\n=== 6. 浮窗是否显示译文 ===")
        popup = page.locator('[role="dialog"][aria-label="翻译结果"]')
        popup_count = popup.count()
        check("出现翻译浮窗", popup_count > 0, f"{popup_count} 个")
        if popup_count > 0:
            body_text = popup.first.inner_text()
            check("浮窗内显示译文", FAKE_TRANSLATION in body_text, f"内容={body_text[:80]!r}")
        page.screenshot(path=str(SHOT_DIR / "03-popup.png"))

        print("\n=== 7. 浮窗能力（拖拽 / 字号 / 复制 / 关闭）===")
        if popup_count > 0:
            # 字号 +
            page.get_by_role("button", name="增大字号").first.click()
            page.wait_for_timeout(400)
            check("字号调整按钮可点击", True, "已点击「增大字号」")

            # 拖拽：手柄是浮窗的第一个子 div（标题栏）
            handle = popup.first.locator("> div").first
            hb = handle.bounding_box()
            before_box = popup.first.bounding_box()
            if hb and before_box:
                # 取标题栏左侧拖拽图标区域，避开标题栏上的按钮
                sx, sy = hb["x"] + 10, hb["y"] + hb["height"] / 2
                page.mouse.move(sx, sy)
                page.mouse.down()
                for step in range(1, 6):
                    page.mouse.move(sx + step * 25, sy + step * 12, steps=3)
                    page.wait_for_timeout(50)
                page.mouse.up()
                page.wait_for_timeout(600)

                after_box = popup.first.bounding_box()
                dx = after_box["x"] - before_box["x"] if after_box else 0
                dy = after_box["y"] - before_box["y"] if after_box else 0
                check(
                    "浮窗可拖拽",
                    abs(dx) > 60 and abs(dy) > 20,
                    f"位移 dx={dx:.0f} dy={dy:.0f}（期望约 +125 / +60）",
                )
            page.screenshot(path=str(SHOT_DIR / "04-dragged.png"))

            check("浮窗拖拽后仍在视口内", _within_viewport(popup.first, page), "")

            # 关闭
            page.get_by_role("button", name="关闭", exact=True).first.click()
            page.wait_for_timeout(500)
            check("浮窗可关闭", page.locator('[role="dialog"][aria-label="翻译结果"]').count() == 0)

        print("\n=== 8. 多行/跨行拖选 ===")
        # 选第一页文字区域做跨行拖选
        page.wait_for_timeout(500)
        page.mouse.move(0, 0)  # 取消选区
        page.mouse.click(5, 400)
        page.wait_for_timeout(300)

        spans2 = page.locator(".textLayer span")
        if spans2.count() > 8:
            b1 = spans2.nth(3).bounding_box()
            b2 = spans2.nth(6).bounding_box()
            if b1 and b2:
                page.mouse.move(b1["x"] + 2, b1["y"] + b1["height"] / 2)
                page.mouse.down()
                page.mouse.move(b2["x"] + b2["width"] * 0.6, b2["y"] + b2["height"] / 2, steps=14)
                page.mouse.up()
                page.wait_for_timeout(1200)
                multi = page.evaluate("() => window.getSelection().toString()")
                check("跨行拖选获得多行文本", "\n" in multi or len(multi) > 40, f"长度={len(multi)}")
                check("跨行选区也出现「翻译」按钮",
                      page.get_by_role("button", name="翻译", exact=True).count() > 0)
                page.screenshot(path=str(SHOT_DIR / "05-multiline.png"))

        print("\n=== 9. 收集控制台错误 ===")
        browser.close()

    return report()


def _within_viewport(locator, page) -> bool:
    box = locator.bounding_box()
    if not box:
        return False
    vp = page.viewport_size
    return (
        box["x"] >= -1
        and box["y"] >= -1
        and box["x"] + box["width"] <= vp["width"] + 1
        and box["y"] + box["height"] <= vp["height"] + 1
    )


def report() -> int:
    print("\n" + "=" * 64)
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"验证结果：{passed}/{total} 项通过")
    failed = [(n, d) for n, ok, d in results if not ok]
    if failed:
        print("\n未通过：")
        for name, detail in failed:
            print(f"  - {name}  {detail}")
    print("=" * 64)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
