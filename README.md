# 科研文献 PDF 精读工具

[English](README.en.md) · [桌面使用说明](DESKTOP.md) · [构建说明](BUILD.md)

读英文论文时，我常常看完一张图，又得翻回去找解释它的那句话。这个阅读器把英文原页留在左边，在右边按段排出中文。点一段译文，就能回到它对应的原文。

![英文原页与本地翻译结果并排显示](docs/reader.png)

截图使用自制英文样例和本地模型，界面取自浏览器版。桌面版和浏览器版共用阅读器。

## 阅读一篇论文

打开带有文字层的 PDF。只想查一句，选中原文即可。要连续阅读，点侧栏的「正文翻译」。译文在原来的位置放不下时，可以点「展开全文」。高亮、笔记和阅读位置保存在本机。

- 默认使用随仓库提供的 [OPUS-MT 英译中模型](academic-translator/backend/models/argos-en-zh-1.9/NOTICE.md)。截图里的 “Model evaluation” 被译成了「示范评价」，这里应读作「模型评估」。短标题和缩写需要核对原文。
- 可选用 DeepSeek。原文片段以及你开启的上下文会发给服务商，可能产生费用。部分网络故障会触发本地回退。未公开文稿建议选择本地模式。
- 扫描件需要先做 OCR。图表区域尽量保留原貌，外部题注参与翻译。复杂绕排、旋转标签和跨页脚注仍可能漏分，重要数值请核对原文。

## 本地运行

在 Windows 上使用 Python 3.12、Node.js 24 和 PowerShell。以下命令从仓库根目录启动共享的前后端，浏览器访问脚本打印的本机地址。按 Ctrl+C 结束。

~~~powershell
$base = '.\academic-translator'
py -3.12 -m venv "$base\backend\.venv"
$py = "$base\backend\.venv\Scripts\python.exe"
& $py -m pip install -r "$base\backend\requirements-dev.txt"
npm ci --prefix "$base\frontend"
.\start.ps1
~~~

要生成 Windows 桌面安装包，在同一个终端继续执行以下命令。打包依赖 Electron 和 PyInstaller。

~~~powershell
& $py -m pip install pyinstaller
npm ci --prefix "$base\desktop"
npm run dist:win --prefix "$base\desktop"
~~~

## 一次难复现的频闪

译文已经显示出来，下面的「展开全文」却一闪一闪。第一次检查了五万多帧，没有复现。后来把 Windows 动画偏好也纳入对照，才发现「减少动画」模式下，全局样式仍保留了 0.01 毫秒过渡。字号刚改完，排版代码就读到了旧高度。下一帧尺寸再变，程序又重新测量。

修复只将该模式下的过渡时间归零。[字号测量](academic-translator/frontend/src/components/PdfViewer/TranslationPaper.tsx)和真实溢出的展开逻辑仍然保留。

| 桌面回归 | 结果 |
| --- | --- |
| [12 处频闪的 13 个观测块](docs/display-check.csv)，每块约 0.55 秒，同一译文前后对照 | 展开按钮出现或消失合计 990 次 → 0 次 |
| 两种动画设置，首开、重开和清缓存重算，每次至少 30 秒 | 78 个观测窗口，345,586 帧，未见反复切换 |
| [4 页缓存复测](docs/cache-check.csv)，单页可见，关闭进程后重开 | 35 块文字与之前一致，上游请求尝试为 0 |

表中是 R2 的特定输入和窗口条件。窗口露出未翻译的邻页时，邻页仍可能发起请求。仓库只收录汇总数据，未附带论文和个人测试记录。

## 测试及代码入口

~~~powershell
Push-Location "$base\backend"
& .\.venv\Scripts\python.exe -X utf8 -m pytest -q
Pop-Location
npm test --prefix "$base\frontend"
npm run build --prefix "$base\frontend"
node --test verify/r2_tables.mjs verify/r2_figures.mjs verify/r2_links.mjs verify/r3/tests/p1_layout.mjs
~~~

[页面分析](academic-translator/frontend/src/services/pageLayout.ts)决定哪些区域参与翻译。[后端](academic-translator/backend/app/services/translation_service.py)选择翻译引擎并处理缓存。[离线校验工具](verify/r3/)用于检查原文到翻译任务的对应关系，部分实验需要另备原始 PDF 与构建记录。开发中用 Codex 辅助实现和编写测试，阅读问题来自实际桌面试用和逐页对照。
