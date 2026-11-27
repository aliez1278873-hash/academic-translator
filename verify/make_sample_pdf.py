"""生成测试用 PDF（含正文、公式、引用编号），用于验证选区与翻译链路。"""

from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch

# 输出到脚本所在目录，避免受当前工作目录影响
OUT = str(Path(__file__).resolve().parent / "sample.pdf")

LINES = [
    "Attention Is All You Need for Academic Reading",
    "",
    "Abstract",
    "We propose a novel attention mechanism that improves translation",
    "accuracy on the WMT benchmark. The model achieves 28.4 BLEU on",
    "English-to-German, outperforming the previous state of the art [12].",
    "",
    "1. Introduction",
    "Recurrent neural networks have been the dominant approach for",
    "sequence modeling. However, their sequential nature precludes",
    "parallelization within training examples. As shown in Fig. 3 and",
    "Eq. (5), the proposed architecture addresses this limitation.",
    "",
    "The loss is defined as L = -sum_i y_i log p_i, and we set the",
    "learning rate to 1e-3 with a warmup schedule of 4000 steps.",
    "Our implementation calls torch.nn.functional.softmax in the",
    "forward pass, and the hyperparameter num_heads was set to 8.",
    "",
    "2. Related Work",
    "Prior work on convolution-based models such as ConvS2S reduced",
    "the path length between positions. Nevertheless, the effective",
    "receptive field remained limited compared to self-attention.",
]


def build() -> None:
    c = canvas.Canvas(OUT, pagesize=LETTER)
    width, height = LETTER

    # ---- 第 1 页 ----
    y = height - 1.0 * inch
    c.setFont("Helvetica-Bold", 14)
    c.drawString(1.0 * inch, y, LINES[0])
    y -= 0.4 * inch
    c.setFont("Helvetica", 11)
    for line in LINES[1:]:
        c.drawString(1.0 * inch, y, line)
        y -= 0.22 * inch

    # ---- 第 2 页（验证翻页与跨页）----
    c.showPage()
    y = height - 1.0 * inch
    c.setFont("Helvetica-Bold", 13)
    c.drawString(1.0 * inch, y, "3. Experiments")
    y -= 0.4 * inch
    c.setFont("Helvetica", 11)
    page2 = [
        "We evaluate the proposed method on three datasets.",
        "The results in Table 2 demonstrate consistent gains across",
        "all metrics. Ablation studies confirm that removing the",
        "multi-head structure degrades performance by 2.1 points.",
        "",
        "A limitation of our approach is the quadratic complexity",
        "with respect to sequence length, which we discuss below.",
    ]
    for line in page2:
        c.drawString(1.0 * inch, y, line)
        y -= 0.22 * inch

    c.save()
    print(f"已生成 {OUT}")


if __name__ == "__main__":
    build()
