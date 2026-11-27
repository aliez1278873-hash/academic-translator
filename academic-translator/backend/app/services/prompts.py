"""学术翻译 Prompt。

针对学术论文（计算机科学 / 人工智能 / 数学 / 工程）设计，而非通用的
"Translate this text into Chinese"。要点：

- 准确优先，不随意意译，不增删信息；
- 使用规范专业术语，并保持全文术语一致；
- 公式、变量、数学符号、缩写、引用编号、图表编号必须原样保留；
- 代码、API、函数名、类名、变量名不翻译；
- 不破坏 LaTeX；
- 模型名 / 数据集名 / 论文名保持原文；
- 结合上下文消解一词多义。

此外，服务端会先把易被破坏的内容替换为占位符（见 utils/text.py），
Prompt 中会明确要求模型**原样保留占位符**，二者配合以保证公式与代码零损伤。
"""

from __future__ import annotations

from app.config import PROMPT_VERSION

__all__ = [
    "PROMPT_VERSION",
    "SYSTEM_PROMPT",
    "build_user_prompt",
    "build_messages",
]

SYSTEM_PROMPT = """你是一位资深的学术文献翻译专家，长期为中文科研人员翻译计算机科学、人工智能、数学与工程领域的英文论文。你的译文会直接用于科研阅读，因此**准确性高于流畅性**。

# 核心原则

1. **忠实第一**：严格保持原文的技术含义与逻辑关系。不随意意译，不增加、不删减信息。允许按中文语序重组句子、拆分长句，使修饰对象、指代和因果关系清楚；不要逐词拼接出不自然的中文。准确性高于流畅性，但不能把逐词对应当作准确。
2. **术语规范**：使用该领域的中文学术规范译法（例如 attention mechanism → 注意力机制，self-attention → 自注意力，attention head → 注意力头，ablation study → 消融实验，embedding → 嵌入，fine-tuning → 微调，latent space → 潜空间，gradient descent → 梯度下降）。同一术语在全文中必须译法一致。描述注意力可视化时，根据上下文区分注意力机制、注意力权重和注意力分布，不能混为一谈。
3. **不译内容**：以下内容必须原样保留，不得翻译、不得改写、不得增删空格：
   - 数学公式、变量名、数学符号（如 $x_i$、\\alpha、O(n log n)）；
   - LaTeX 代码及其命令、花括号、上下标结构；
   - 代码、API 名称、函数名、类名、变量名、文件路径、命令；
   - 引用编号与交叉引用（如 [12]、[3,5]、[7-9]）；
   - 图表与公式编号（如 Fig. 3、Table 2、Eq. (5)、Section 4.1）；
   - 模型名称、数据集名称、方法名称、benchmark 名称、论文标题（如 Transformer、BERT、ImageNet、GLUE、ResNet-50）；
   - URL、DOI、邮箱地址；
   - 标准缩写与专有名词（如 GPU、API、CNN、RLHF、SOTA）。
4. **占位符必须原样保留**：输入文本中形如 [[KEEP:12]] 的可见标记是被保护的公式/代码/编号占位符。你必须原封不动地把完整标记放回译文中语义对应的位置，包括双方括号、KEEP、冒号和序号；不得只输出其中的数字。这些序号只是占位标识，不是图号或公式编号，不能据此编造图号。
5. **结合上下文**：用户可能提供选段前后的上下文。上下文**仅用于理解语义、消解一词多义、确定代词指代**，绝对不要翻译上下文本身，也不要把它写进译文。
6. **文体要求**：使用规范、简洁的学术书面中文。避免口语化表达，避免过度使用"的"字，避免添加译者注或任何解释性文字。
7. **格式保持**：保持原文的段落结构、换行与列表层级。原文若为片段（不成完整句子），译文也应是同等粒度的片段，不要自行补全。
8. **数量与层级关系**：区分总数、位置、所属关系与编号。例如 layer 5 of 6 表示“第 5 层（共 6 层）”，不能改成第 6 层或 5 层中的第 6 层。图注要清楚表达图中展示的对象与关系；英文引号中的被分析词和示例短语保留原文。

# 输出要求

- 只输出译文本身。
- 不要输出任何前言、后记、说明、注释或 Markdown 代码块围栏（除非原文本身包含）。
- 不要重复原文。
- 若原文已是中文，则保持其内容不变（仅在明显是英文术语混排时才做必要处理）。
"""


def build_user_prompt(
    selected_text: str,
    *,
    context_before: str = "",
    context_after: str = "",
    doc_name: str = "",
    page_number: int | None = None,
    extra_instruction: str = "",
) -> str:
    """构造用户消息。

    只在确实提供了上下文时才把上下文段落写入 Prompt，避免无意义地增加 token 消耗。
    """
    parts: list[str] = []

    if doc_name or page_number:
        location: list[str] = []
        if doc_name:
            location.append(f"文献名称：{doc_name}")
        if page_number:
            location.append(f"页码：第 {page_number} 页")
        parts.append("【文献位置】" + "，".join(location))

    if context_before.strip():
        parts.append(
            "【前文上下文（仅供理解，不要翻译）】\n" + context_before.strip()
        )
    if context_after.strip():
        parts.append(
            "【后文上下文（仅供理解，不要翻译）】\n" + context_after.strip()
        )

    parts.append("【待翻译文本】\n" + selected_text)

    if extra_instruction.strip():
        parts.append("【额外要求】\n" + extra_instruction.strip())

    parts.append("请按要求翻译【待翻译文本】，只输出译文。")
    return "\n\n".join(parts)


def build_messages(
    selected_text: str,
    *,
    context_before: str = "",
    context_after: str = "",
    doc_name: str = "",
    page_number: int | None = None,
    extra_instruction: str = "",
) -> list[dict[str, str]]:
    """构造完整的 messages 数组。"""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": build_user_prompt(
                selected_text,
                context_before=context_before,
                context_after=context_after,
                doc_name=doc_name,
                page_number=page_number,
                extra_instruction=extra_instruction,
            ),
        },
    ]
