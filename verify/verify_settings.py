"""验证设置页的「记住 API Key」交互（真实 Chrome）。

覆盖：
  - 设置页能打开并显示 Key 配置区
  - 存在「记住 API Key」勾选框，默认勾选
  - 输入 Key 并保存后，界面显示「已加密保存」
  - 状态栏显示「(已加密保存)」
"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
FRONTEND_URL = "http://localhost:5173"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SHOT = ROOT / "shots"

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  [{'OK  ' if ok else 'FAIL'}] {name}" + (f"  — {detail}" if detail else ""))


def main() -> int:
    SHOT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 950})
        page.on("pageerror", lambda e: print(f"    [pageerror] {e}"))

        page.goto(FRONTEND_URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2500)

        print("\n=== 1. 打开设置 ===")
        page.get_by_role("button", name="设置").first.click()
        page.wait_for_timeout(1200)
        check("设置对话框已打开", page.locator('[role="dialog"][aria-label="设置"]').count() > 0)

        print("\n=== 2. 「记住」勾选框 ===")
        remember = page.get_by_text("记住 API Key", exact=False)
        check("存在「记住 API Key」选项", remember.count() > 0, f"匹配 {remember.count()}")

        # 勾选框默认应为勾选
        boxes = page.locator('[role="dialog"][aria-label="设置"] input[type=checkbox]')
        n = boxes.count()
        first_checked = boxes.first.is_checked() if n > 0 else False
        check("默认勾选（默认加密保存）", first_checked, f"共 {n} 个勾选框，第一个 checked={first_checked}")

        print("\n=== 3. 输入并保存 Key ===")
        page.get_by_placeholder("粘贴 DeepSeek API Key（sk-…）").fill(
            "sk-ui-test-abcdefghijklmnopqrst"
        )
        page.screenshot(path=str(SHOT / "settings-1-filled.png"))

        page.get_by_role("button", name="保存", exact=True).first.click()
        page.wait_for_timeout(2500)

        dlg_text = page.locator('[role="dialog"][aria-label="设置"]').inner_text()
        check(
            "显示「已加密保存，重启后自动读取」",
            "已加密保存" in dlg_text,
            dlg_text.replace("\n", " | ")[:200],
        )
        check("显示掩码而非明文", "sk-u******qrst" in dlg_text and "sk-ui-test-abcdefghijklmnopqrst" not in dlg_text)
        page.screenshot(path=str(SHOT / "settings-2-saved.png"))

        print("\n=== 4. 关闭设置后状态栏显示 ===")
        page.get_by_role("button", name="关闭设置").first.click()
        page.wait_for_timeout(1000)
        footer = page.locator("footer").inner_text()
        check("状态栏显示已加密保存", "已加密保存" in footer, footer.replace("\n", " | "))

        print("\n=== 5. 取消勾选 → 改为仅本次运行 ===")
        page.get_by_role("button", name="设置").first.click()
        page.wait_for_timeout(1200)
        boxes = page.locator('[role="dialog"][aria-label="设置"] input[type=checkbox]')
        boxes.first.uncheck()
        page.wait_for_timeout(2500)
        dlg_text2 = page.locator('[role="dialog"][aria-label="设置"]').inner_text()
        check(
            "取消勾选后变为「仅本次运行」",
            "仅本次运行" in dlg_text2,
            dlg_text2.replace("\n", " | ")[:200],
        )
        page.screenshot(path=str(SHOT / "settings-3-runtime.png"))

        # 清理：删除测试 Key
        page.get_by_role("button", name="清除").first.click()
        page.wait_for_timeout(600)
        page.get_by_role("button", name="确认清除").first.click()
        page.wait_for_timeout(1500)
        check("一键清除可用", "尚未配置" in page.locator('[role="dialog"][aria-label="设置"]').inner_text())

        browser.close()

    print("\n" + "=" * 64)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"设置页验证：{passed}/{len(results)} 项通过")
    failed = [(n, d) for n, ok, d in results if not ok]
    for name, detail in failed:
        print(f"  - {name}  {detail}")
    print("=" * 64)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
