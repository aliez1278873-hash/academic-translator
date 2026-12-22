# T1.2.1 与 T1.3 离线复核

从仓库根目录运行。只依赖本地 Python 环境、已归档证据和隔离的无头浏览器。当前采集适配器只接受显式选择的首轮 live 归档，运行时不连接模型。PDF 作为只读指纹输入。$pdf 须指向原始文献。

~~~powershell
$base = 'run-tmp/R3/baseline/alexnet'
$rev = 'run-tmp/R3/baseline/alexnet-v1.2'
$pre = 'run-tmp/R3/baseline/alexnet-v1.1-precheck'
$parent = 'R3-20261213-195854-f660518e-932ec7ef'
python -B -X utf8 verify/r3/validate_source.py $base --annotations "$rev/annotations"
python -B -X utf8 verify/r3/tests/test_consistency.py $base
python -B -X utf8 verify/r3/tests/test_trace.py
python -B -X utf8 verify/r3/run_manager.py audit --run-id R3-20261218-214822-f660518e-1f49a99a --build run-tmp/R2/final
~~~

若需要复建基准，第三个参数必须指向全新位置。旧版采集数据通过哈希引用，source 路径按父候选目录解析，annotations 路径按修订目录解析。decisions.json 保存已确认口径，区域原审查标记与口径决定分开存储。rules-v1.2.json 是本机审校输入。公式上下文内有重复字母时支持第三个参数显式指定局部偏移。

~~~powershell
python -B -X utf8 verify/r3/revision.py $base "$pre/rules-v1.2.json" $newDestination
~~~

需要**新建运行**时使用下列命令。脚本先绑定预期输入和版本，复测用例，单独处理试点页，再处理全文并比较试点结果，最后测试页面并封存文件。旧源码只作为已核验的哈希证据，旧版失败注入结果来自补强前的 before.json。测试脚本的 --snapshot 会加载 Python 代码，仅适用于已审查的本地验证器。

~~~powershell
python -B -X utf8 verify/r3/trace_run.py --base $base --revision $rev --precheck $pre --version alexnet-v1.2 --parent-run $parent --batch live --pilot 7 --pdf $pdf --build run-tmp/R2/final
~~~

- page-N.json 为本页源区域和生产证据。events.jsonl 内 evidence 使用相对于历史基准的路径加 JSON Pointer，calls.row 从 1 计数。pN-issue-NN 仅为该页问题数组的可读索引。
- regions.jsonl 的 ranges 采用规范化父区域内的 Unicode 码点偏移，左闭右开。events.matches.spans 列出相应的原始范围及原始行。spans 为阅读方便会跨过空白，计数以 offsets 并集为准。alignment 里的 producer 是对应生产块文字的局部范围，公式标签映回同一占位符。
- task、excluded、unknown 互斥。displayed 和 failed 是 task 内部的阶段记录。duplicate 为任务范围重复，echoes 为译文短语重合线索。跨页按段落 ID 去重。
- 不对快照未记录的生产阶段补值。仅有几何重合、摘要一致或译文重合时须结合其他证据再判断。不得把离线测试通过解读为译文质量通过。论文、真实测试材料和全部衍生报告只存放于 Git 忽略目录。
