# R3 离线验证工具

这里记录了原文基准与历史验收的操作方法。部分脚本需要自行提供测试论文、桌面构建及本机运行记录。仓库不含这些文件。在项目根目录使用 Python 3.12 或以上版本，复用本机 pdfminer.six、pypdf、Pillow、Playwright、Chromium 或 Chrome、Poppler 的 pdftoppm。使用普通 Python 模式，勿用 -O 禁用测试断言。无需设置翻译凭据。测试使用合成数据和隔离的临时浏览器上下文。

## 复核已有数据

~~~powershell
$base = 'run-tmp/R3/baseline/alexnet'
$build = 'run-tmp/R2/final'
python -B -X utf8 verify/r3/evidence.py verify --baseline $base
python -B -X utf8 verify/r3/validate_source.py $base
python -B -X utf8 verify/r3/tests/test_baseline.py -v
python -B -X utf8 verify/r3/tests/test_run_manager.py
python -B -X utf8 verify/r3/tests/test_review.py "$base/review/index.html"
~~~

把 $pdf 设为对应原始 PDF 的绝对路径。record 创建一次新的离线验证，强制显式提供输入、页数及标注版本。它会复算构建清单中的各项、检查历史导入、原文标注、HTML 及浏览器行为，并在临时副本中运行反例。历史请求只保留来源身份。本工具不发出翻译请求。

~~~powershell
python -B -X utf8 verify/r3/run_manager.py record --build $build --pdf $pdf --baseline $base --version alexnet-v1-candidate --pages 9
python -B -X utf8 verify/r3/run_manager.py audit --run-id $runId --build $build
python -B -X utf8 verify/r3/run_manager.py compare --run-id $runId --run-id $otherId
~~~

$runId 和 $otherId 填各自的 record 输出值。禁止以时间排序自动挑选某次测试。audit 读指定编号的 expected.json、manifest.json 和独立 seals 索引，重算证据哈希。带 --build 时另复核磁盘构建。compare 对每个编号分别执行文件审核，输出分开的记录。退出码 0 仅表示指定范围通过，2 表示失败、缺失或拒绝。中断或不完整的批次保留，用新编号重测。封存摘要用于发现误改，保留外部可信副本才能抵御同时篡改数据和索引。

## 首次导入和新建基准

仅对审查过的输入使用。$source 是历史报告所在目录，$new 是尚未使用的新文档目录，位于 run-tmp/R3/baseline 下。evidence.py 的文件名和 JSON 字段清单专用于已知历史资料。先审查文件来源、敏感内容与清单，再明确填写 $approved。不得整目录导入，禁止把配置、个人资料和密钥作为输入。

~~~powershell
python -B -X utf8 verify/r3/evidence.py inventory --source $source
python -B -X utf8 verify/r3/evidence.py import --source $source --baseline $new --build $build --pdf $pdf --approved-sha256 $approved
python -B -X utf8 verify/r3/evidence.py verify --baseline $new --source $source
~~~

原文提取和标注可以独立进行，无需历史记录。$spec 指向根据原始 PDF、逐页图和原始行编写的本地 editorial.json。现有样例保存在标注目录内，仅供本机使用。先检查初稿，再冻结，生成后不能覆盖。修订时换新目录和版本，保留旧版与运行索引。

~~~powershell
python -B -X utf8 verify/r3/pdf_source.py $pdf "$new/source"
python -B -X utf8 verify/r3/baseline.py $new $spec
python -B -X utf8 verify/r3/baseline.py $new $spec --freeze
python -B -X utf8 verify/r3/validate_source.py $new
python -B -X utf8 verify/r3/review_html.py $new
python -B -X utf8 verify/r3/review_notes.py $pdf $new
~~~

- 采集层使用 PDF 页引用、绘制顺序、CID、字形框、物理行片段和图形记录。左上为原点，坐标单位 PDF 点。显示图片按 216 DPI 渲染。
- 标注按独立阅读顺序列出 regions。每项包含页号和两位区域序号、角色、同页原始行号范围、可选所属段落编号。无文本的区域用短横线和 boxes。对独立式、行内式、图中文字、跨页连接、标号、图形归属和争议分别给出判断。所有固定坐标、专有术语和文本锚点仅在本机标注数据内。
- normalization.jsonl 使用 Unicode 码点的左闭右开区间。to_raw 指向父区域原始文本，line_offsets 再关联原始行和字形。校订读法与原始偏移分别保存。统计时按父区域掩码去重，内嵌保护对象不再相加，跨页按段落 ID 去重。
- 页面每个原始行和绘制对象须有明确归属。校验器拒绝缺项、重复 ID、越界、未解释的提取差异及预先声明人工通过的候选。检测一致性无法代替审稿人确认。对于其他论文，先独立制作标注数据并检查其特有的 PDF 编码、页面旋转、布局及保护需求。
- 归档材料、论文及其衍生文件都只留在被忽略的 run-tmp/R3 目录。仓库可审查范围限本工具源码、模板和合成测试。不得把本地运行数据加入 Git。
