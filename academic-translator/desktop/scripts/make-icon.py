"""生成应用图标（icon.ico）。

纯代码绘制：一张蓝底圆角 + 白色「译」字的多尺寸 ico。
用 Pillow 生成（若不可用则打印提示并跳过，构建仍可继续）。
"""

from __future__ import annotations

import sys
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "resources"
ICON_PATH = OUT_DIR / "icon.ico"

# ico 需要包含多个尺寸，Windows 才能在任务栏/桌面/开始菜单都清晰显示
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

ACCENT = (47, 111, 208)  # 与前端主色 --c-accent 一致
INK = (255, 255, 255)


def build() -> int:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("未安装 Pillow，跳过图标生成。可执行：pip install pillow")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 用最大尺寸绘制，再缩放出各尺寸，边缘更平滑
    base_size = 1024
    image = Image.new("RGBA", (base_size, base_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # 圆角矩形背景（macOS/Windows 11 风格）
    radius = int(base_size * 0.22)
    draw.rounded_rectangle(
        [(0, 0), (base_size - 1, base_size - 1)], radius=radius, fill=ACCENT
    )

    # 找得到中文字体就用「译」，否则退回「A」
    glyph = "译"
    font = None
    for candidate in (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
    ):
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, int(base_size * 0.62))
                break
            except OSError:
                continue

    if font is None:
        glyph = "A"
        try:
            font = ImageFont.truetype("arialbd.ttf", int(base_size * 0.62))
        except OSError:
            font = ImageFont.load_default()

    # 居中绘制字形
    try:
        left, top, right, bottom = draw.textbbox((0, 0), glyph, font=font)
        width, height = right - left, bottom - top
        draw.text(
            ((base_size - width) / 2 - left, (base_size - height) / 2 - top),
            glyph,
            font=font,
            fill=INK,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"绘制字形失败：{exc}")

    # 写出多尺寸 ico
    image.save(ICON_PATH, format="ICO", sizes=SIZES)
    print(f"已生成图标：{ICON_PATH}（{ICON_PATH.stat().st_size / 1024:.1f} KB，{len(SIZES)} 种尺寸）")
    return 0


if __name__ == "__main__":
    sys.exit(build())
