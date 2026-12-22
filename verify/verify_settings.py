"""验证设置页的「记住 API Key」交互（真实 Chrome）。

覆盖：
  - 设置页能打开并显示 Key 配置区
  - 存在「记住 API Key」勾选框，默认勾选
  - 输入 Key 并保存后，界面显示「已加密保存」
  - 重新打开设置页后仍显示「已加密保存」
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
from verify_desktop_redesign import CHROME, URL, install_api_mocks

ROOT = Path(__file__).resolve().parent
SHOT = Path(os.environ.get("SETTINGS_SHOTS", ROOT / "shots"))

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  [{'OK  ' if ok else 'FAIL'}] {name}" + (f"  — {detail}" if detail else ""))


def main() -> int:
    SHOT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 950})
        page.on("pageerror", lambda e: print(f"    [pageerror] {e}"))
        install_api_mocks(page, [])
        key_status = {"configured": False, "source": "none", "persisted": False, "persist_available": True}

        def mock_key_status(route):
            request = route.request
            if request.method == "PUT":
                assert request.post_data_json["persist"] is True
                key_status.update(configured=True, source="saved", persisted=True, masked="sk-u******qrst")
            elif request.method == "POST":
                assert parse_qs(urlsplit(request.url).query) == {"persist": ["false"]}
                key_status.update(source="runtime", persisted=False)
            elif request.method == "DELETE":
                key_status.update(configured=False, source="none", persisted=False, masked="")
            route.fulfill(json=key_status)

        page.route("**/api/settings/api-key**", mock_key_status)
        page.goto(URL, wait_until="domcontentloaded", timeout=60_000)

        print("\n=== 1. 打开设置 ===")
        page.get_by_role("button", name="设置", exact=True).first.click()
        dialog = page.get_by_role("dialog", name="设置", exact=True)
        expect(dialog).to_be_visible()
        page.get_by_role("radio", name=re.compile("DeepSeek API")).check()
        check("设置对话框已打开", dialog.is_visible())

        print("\n=== 2. 「记住」勾选框 ===")
        remember = page.get_by_role("checkbox", name=re.compile("在这台电脑上记住密钥"))
        check("存在「记住 API Key」选项", remember.count() > 0, f"匹配 {remember.count()}")

        # 勾选框默认应为勾选
        check("默认勾选（默认加密保存）", remember.is_checked())

        print("\n=== 3. 输入并保存 Key ===")
        page.get_by_placeholder("粘贴 DeepSeek API Key（sk-…）").fill(
            "sk-ui-test-abcdefghijklmnopqrst"
        )
        page.screenshot(path=str(SHOT / "settings-1-filled.png"))

        page.get_by_role("button", name="保存密钥", exact=True).click()
        expect(dialog.get_by_text("已加密保存，重启后自动读取", exact=True)).to_be_visible()
        dlg_text = dialog.inner_text()
        check(
            "显示「已加密保存，重启后自动读取」",
            "已加密保存" in dlg_text,
            dlg_text.replace("\n", " | ")[:200],
        )
        check("显示掩码而非明文", "sk-u******qrst" in dlg_text and "sk-ui-test-abcdefghijklmnopqrst" not in dlg_text)
        page.screenshot(path=str(SHOT / "settings-2-saved.png"))

        print("\n=== 4. 重新打开设置，确认保存状态 ===")
        page.get_by_role("button", name="完成", exact=True).click()
        page.get_by_role("button", name="设置", exact=True).first.click()
        page.get_by_text("已加密保存", exact=False).first.wait_for()
        check("设置仍显示已加密保存", True)

        print("\n=== 5. 取消勾选 → 改为仅本次运行 ===")
        remember.uncheck()
        expect(dialog.get_by_text("仅本次运行，重启后需重新填写", exact=True)).to_be_visible()
        dlg_text2 = dialog.inner_text()
        check(
            "取消勾选后变为「仅本次运行」",
            "仅本次运行" in dlg_text2,
            dlg_text2.replace("\n", " | ")[:200],
        )
        page.screenshot(path=str(SHOT / "settings-3-runtime.png"))

        # 清理：删除测试 Key
        page.get_by_role("button", name="清除", exact=True).click()
        page.get_by_role("button", name="确认清除").first.click()
        expect(dialog.get_by_text("请填写 API Key，或选择免费本地模型。", exact=True)).to_be_visible()
        check("一键清除可用", True)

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
