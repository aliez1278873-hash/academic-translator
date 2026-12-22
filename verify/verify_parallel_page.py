"""Real-paper gate. Run against Vite with a local copy of arXiv:1610.02391v4."""
import argparse
import base64
import io
from inline_ink_reference import generate
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright, expect
from verify_desktop_redesign import CHROME


# Independently transcribed anchors in displayed PDF points. These values are
# assertions only. Neither the production analyzer nor renderer consumes them.
GOLD = [
    ("caption", "Fig. 2", 42, 272),
    ("body", "A drawback", 42, 332),
    ("body", "Other methods", 42, 518),
    ("heading", "3 Grad-CAM", 297, 332),
    ("body", "A number", 297, 358),
    ("body", "As shown", 297, 532),
    ("body", "During computation", 297, 703),
    ("footnote", "Empirically", 297, 735),
]
CHINESE = [
    "图 2. Grad-CAM 方法概览。输入图像及关注的类别后，网络先计算该类的得分。只将目标类别的梯度设为一，其余置零，再反向传播至卷积特征图。得到的蓝色热图与引导反向传播的结果逐点相乘，产生兼具高分辨率和类别区分度的可视化。",
    "CAM 要求特征图直接位于 softmax 层之前，所以它只适用于特定的网络结构（卷积特征图 § 全局平均池化 § softmax 层）。有些分类任务的精度会因此下降，图像描述和视觉问答也难以采用这种结构。我们利用梯度组合特征图，可直接应用于已有网络。对于全卷积网络，CAM 是 Grad-CAM 的特例。",
    "其他方法通过扰动输入来定位目标。Zeiler 和 Fergus [57] 遮住部分图像后重新分类，相关物体被遮挡时，得分通常下降。Oquab 等人 [43] 则对包含某个像素的多个图块进行分类，平均其得分。我们只需一次前向传播和部分反向传播，效率通常高一个数量级。Zhang 等人 [58] 使用概率模型寻找有区分度的区域，其方法计算量更高且限于分类网络。在定量与定性评估中，Grad-CAM 均表现更好。",
    "3  Grad-CAM",
    "已有研究指出，深层卷积网络能捕捉更高层的视觉概念 [6, 41]。卷积层还保留了全连接层会丢失的空间信息。因此最后几个卷积层往往能兼顾语义和空间细节。这些层中的神经元寻找与类别有关的信息，例如物体的局部。Grad-CAM 利用流入最后一个卷积层的梯度来衡量神经元对特定决策的重要性。该技术也能解释其他层的激活，本文主要研究输出层决策。",
    "如图 2 所示，为得到类别定位图 §，设其宽为 §、高为 §。对于类别 §，先求类别 § 的得分 §（进入 softmax 之前）相对于卷积特征图 § 的梯度，即 §。将回传的梯度做全局平均池化§，沿宽、高两个维度（索引为 § 和 §）求均值，即得到神经元的重要性权重 §。",
    "在沿激活值向后传播梯度并计算 § 时，实际计算过程相当于",
    "实验表明，全局平均池化的效果优于全局最大池化，详见附录。",
]


def verify(browser, url, data, out, scale, long):
    page = browser.new_page(viewport={"width": 1220 * scale, "height": 855 * scale}, device_scale_factor=1)
    try:
        page.goto(url)
        layout = page.evaluate("""async ([data,scale,long,chinese]) =>
          (await import('/tests/layoutProof.tsx')).proof(data,scale,long,chinese)""",
                               [data, scale, long, CHINESE])
        blocks = layout["blocks"]
        assert len(blocks) == len(GOLD) and not layout["review"], layout
        for b, (role, start, x, y) in zip(blocks, GOLD, strict=True):
            assert b["role"] == role and b["text"].startswith(start), b
            assert abs(b["x"]-x) < 2 and abs(b["y"]-y) < b["font"], b
        assert blocks[-1]["marker"] == "2"
        formula = blocks[5]["formulas"][7]
        assert formula["label"] == "∂yc∂Ak" and formula["x"] <= 518.4 and formula["x"]+formula["w"] >= 532.8
        assert formula["y"] < 578 and formula["y"]+formula["h"] > 593
        # The old rectangular crop also contained ink from the preceding line
        # and a superscript on the next line. Keep the full original crop as
        # the oracle, with just those unrelated text paints hidden.
        ref=io.BytesIO()
        generate(io.BytesIO(base64.b64decode(data)),ref,gradcam=True)
        assert page.evaluate("""async ([f,scale,data]) => {
            const {openPdf}=await import('/src/services/pdfService.ts');
            const {doc}=await openPdf(Uint8Array.fromBase64(data).buffer);
            const pdfPage=await doc.getPage(4), source=document.createElement('canvas');
            const viewport=pdfPage.getViewport({scale});
            source.width=Math.floor(viewport.width);source.height=Math.floor(viewport.height);
            await pdfPage.render({canvas:source,viewport}).promise;
            const crop = document.querySelector('canvas[aria-label="∂yc∂Ak"]');
            const ratio = scale;
            const x = Math.floor(f.x * ratio), y = Math.floor(f.y * ratio);
            const w = Math.ceil((f.x + f.w) * ratio) - x, h = Math.ceil((f.y + f.h) * ratio) - y;
            if (!crop || crop.width !== w) return false;
            const a = source.getContext('2d').getImageData(x,y,w,h).data;
            const reconstructed=document.createElement('canvas');
            reconstructed.width=w;reconstructed.height=h;
            const ctx=reconstructed.getContext('2d');
            ctx.fillStyle='#fff';ctx.fillRect(0,0,w,h);
            ctx.drawImage(crop,0,Math.floor(Number(crop.dataset.inkY)*ratio+.00001)-y);
            const b = ctx.getImageData(0,0,w,h).data;
            await doc.destroy();
            return a.every((v,i) => v === b[i]);
        }""", [formula,scale,base64.b64encode(ref.getvalue()).decode()])
        assert page.locator('[data-role=footnote]').inner_text().startswith("2")
        target = page.locator('[data-block="' + blocks[5]["id"] + '"]')
        if long:
            measured = target.locator('div > div').first.evaluate("e=>e.offsetHeight")
            assert measured >= blocks[5]["h"]*1.5
            expand = target.get_by_role("button", name="展开全文")
            expand.click()
            dialog = target.get_by_role("dialog")
            expect(dialog).to_be_visible()
            paper_bounds = page.locator(".translation-paper").bounding_box()
            dialog_bounds = dialog.bounding_box()
            assert dialog_bounds["x"] >= paper_bounds["x"] - 1
            assert dialog_bounds["x"] + dialog_bounds["width"] <= paper_bounds["x"] + paper_bounds["width"] + 1
            expect(dialog.get_by_role("img", name="∂yc∂Ak", exact=True)).to_be_visible()
            assert dialog.inner_text().count("逐一对照") == 18
            if scale == 1:
                page.screenshot(path=out/"long-expanded.png")
            dialog.get_by_role("button", name="关闭全文").click()
            expect(expand).to_be_focused()
        else:
            target.click(position={"x": 2, "y": 3})
        anchor = page.locator('[data-proof-location]').bounding_box()
        assert anchor and abs(anchor["y"]/scale-532) < 10
        page.locator('[data-proof-location]').evaluate("e=>e.remove()")
        page.mouse.move(0, 0)
        original = Image.open(io.BytesIO(page.locator("main > canvas").screenshot())).convert("RGB")
        translated = Image.open(io.BytesIO(page.locator(".translation-paper").screenshot())).convert("RGB")
        for area in [(42, 91, 535, 269), (345, 636, 537, 696), (40, 62, 535, 82)]:
            crop = tuple(v*scale for v in area)
            assert ImageChops.difference(original.crop(crop), translated.crop(crop)).getbbox() is None, area
        name = f'{"long" if long else "normal"}-{scale}x'
        page.locator('main').screenshot(path=out/f"{name}.png")
        print(name, "PASS", flush=True)
    finally:
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:5173")
    parser.add_argument("--out", type=Path, default=Path("run-tmp/parallel-page"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    data = base64.b64encode(args.pdf.read_bytes()).decode()
    with sync_playwright() as pw, pw.chromium.launch(executable_path=CHROME) as browser:
        for zoom in (1, 2):
            for stress in (False, True):
                verify(browser, args.url, data, args.out, zoom, stress)
