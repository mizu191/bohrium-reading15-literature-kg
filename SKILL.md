---
name: literature-knowledge-graph
description: 从科研论文中抽取实体与关系、逐条绑定原文证据并支持图谱查询的文献知识图谱构建工作流。当任务要求把一批论文转成带证据的节点与边、跨篇对齐实体、增量加入新论文、执行图谱查询或交付可复核的结构化图谱结果时使用；单纯摘要、翻译或不需要结构化图谱的问答不使用。
---

# 文献知识图谱构建

把实际论文语料转成可查询、每个节点和边均可回溯源文的图谱。模型负责阅读与判断；校验、
查询、来源哈希和结果组装由随附 Python 标准库脚本完成。脚本从已加载 Skill 目录解析，
官方路径为 `/skills/weekly-skill`，不从当前工作目录猜测。

## 0. 不可违反的边界

1. 只抽原文真实出现的对象、关系、数值和元数据；共现、推测或常识不建直接边。
2. 每条证据使用独立 `source_id`、原始 JATS `paragraph_id` 和该段连续逐字 `quote`；
   不加 `primary:` 前缀，不伪造 PDF 页码，不跨段拼接。
3. 同名通用术语不等于同一样品、模型实例、数据集或条件。不同论文的条件、样本和数值结论
   不得合成一个结论；同篇不同文件格式不算跨篇证据。
4. 未报告、无法判断和冲突分别保留。查询无命中不表示论文否定该对象。
5. `result.json` 必须有精确 `case_id` 和实际 `case.json` 契约要求的全部字段。

## 1. 盘点输入并提前保存 partial

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/inspect_corpus.py \
  --input /input --out /app/work/corpus-index.json \
  --export-dir /app/work/corpus
```

读取实际 `case.json`、`task.md`、`corpus-manifest.json` 和材料，按 manifest 确认
primary/secondary 的 DOI、title、authors，不得套错论文。优先阅读导出的
`/app/work/corpus/primary.txt` 与 `secondary.txt`；`[段落ID]` 是证据定位。
未识别出段落时查看真实 JSON 结构，不得直接判为空论文。

识别论文元数据后先写 `/app/work/graph.json`（此时节点和边可为空），立即保存部分结果：

```bash
python3 /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --graph /app/work/graph.json --input /input \
  --status partial --status-reason "抽取与证据核验尚在进行" \
  --out /app/output/result.json
```

## 2. 阅读、建图与增量对齐

开始写图前读取 `references/graph-schema.json` 和 `references/taxonomy.md`。图为 schema v2.0，
顶层含 `papers`、`nodes`、`edges`、`alignment`。节点类型仅
`researcher | material | method | task | metric | conclusion`；边类型仅
`uses | evaluates | compares | outperforms | achieves | supports | contradicts | measures`。
节点证据另含 `mention_type=self_stated|cited_other|review_synthesis`；边须符合方向、端点类型和
条件约束。`outperforms`、`achieves`、`contradicts` 必须有非空 `condition`，数值条件保留原文数值。

按以下顺序一次完成主要判断，避免逐节点反复调用工具：

1. 完整阅读 primary，再完整阅读 secondary，只抽任务相关对象，不为凑齐类型而补对象。
2. 篇内全称、简称和大小写变体归入同一节点 `aliases`；同名不同物拆节点。区分化学概念、
   物理样品、通用方法、模型实例、指标定义和数值结论。
3. 只为明确表达建边；跨句推理标 `indirect`，方向不明则不建边并写入不确定项。
4. primary 的节点/边 ID 不重排；secondary 新对象从当前最大编号继续。跨篇合并优先保留
   primary 规范节点，将另一篇名称和证据全部折叠进去，不留重复候选节点。
5. `merged` 的 `node_ids=[canonical_id]`；`kept_separate/undetermined` 的
   `canonical_id=null` 且保留至少两个节点。候选名称、证据与最终节点必须一致。

证据绑定或校验修复时用 `find_evidence.py` 按名称查真实段落、按 `paragraph_id` 回读原文，
从返回的 `text` 复制连续逐字 `quote`，不要臆造段落 ID 或引文：

```bash
python3 /skills/weekly-skill/scripts/find_evidence.py --input /input --term "DFT"
python3 /skills/weekly-skill/scripts/find_evidence.py \
  --input /input --source-id primary --paragraph-id p12
```

在每个批量新增或对齐阶段结束后，把实际操作写入 `/app/work/change-records.json`，每项至少含
`action`、`target_id`、`detail`，对齐操作另含 `alignment_id`。可用 `record_change.py` 追加，
也可一次写入本阶段的操作数组；不要为每个节点单独调用命令，不要从最终图反推操作历史。

## 3. 校验、真实查询与最终输出

先校验图；有 error 必须修复后重跑：

```bash
python3 /skills/weekly-skill/scripts/validate_graph.py \
  --graph /app/work/graph.json --input /input \
  --report /app/output/evidence-validation.json
cp /app/work/graph.json /app/output/graph.json
```

校验器检查结构、ID、端点、条件、对齐一致性，并逐条核对段落 ID 与引文。success 要求报告
`content_check_complete=true`，即所有声明来源均已识别且全部证据项完成内容核验；仅结构 `ok=true`
不够。材料未被识别时，报告必须明确说明未覆盖范围。

根据 `task.md` 的真实问题执行至少三个查询。默认计划选择实际图中的主要实体、主要关系和
跨篇记录；需要特定名称、路径或邻域时，复制 `templates/query-plan.json` 修改后传入 `--plan`：

```bash
python3 /skills/weekly-skill/scripts/run_queries.py \
  --graph /app/output/graph.json --out-dir /app/output \
  --records /app/work/query-records.json
```

每次实际返回均含答案、结果子图、证据和 `undetermined`。查询记录绑定当前图谱 SHA-256；
图谱任何修改后都必须重跑查询，旧记录不能装入新结果。计划不等于执行结果，任一失败会非零退出。

把未报告、不确定、冲突写入 `/app/work/boundaries.json`（模板在 `templates/boundaries.json`），
然后组装并检查：

```bash
python3 /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --graph /app/output/graph.json --input /input \
  --queries /app/work/query-records.json \
  --boundaries /app/work/boundaries.json \
  --changes /app/work/change-records.json \
  --evidence-report /app/output/evidence-validation.json \
  --out /app/output/result.json
python3 /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json \
  --graph /app/output/graph.json \
  --evidence-report /app/output/evidence-validation.json \
  --report /app/output/result-validation.json
```

契约字段优先：字段列表填写在顶层；JSON Schema/嵌套模板按声明路径填写。案例特有字段用
`--extra /app/work/extra.json` 提供，不编造同义字段。success 必须有至少三个与当前图哈希匹配的真实查询、
与当前图哈希匹配且内容覆盖完整的核验报告、一致的内嵌图和实际操作记录。最终化失败会返回非零，并保留已有非 success 结果，
或把可能陈旧的 success 降级为含具体错误的 partial；修复后必须重跑两个检查脚本。

状态含义：`success`=全部完成；`partial`=部分完成并说明缺口；`unable`=无可用结果；
`refused`=超出材料范围或需拒答。非 success 必须有 `status_reason` 和全部契约字段，
空占位不表示论文否定该内容。

## 4. 异常处置

| 情况 | 处置 |
| --- | --- |
| 材料缺失/无法解析 | 列出缺失与未覆盖范围；能完成的部分照做，状态为 partial 或 unable。 |
| 同名或证据不足 | 同物合并、异物分开；不能判断为 undetermined，不强行对齐。 |
| 来源冲突 | 各方结论和证据分别保留，冲突写入 boundaries，不删除不利证据。 |
| 查询无结果 | 保存 `count=0` 和范围说明，不伪造命中。 |
| 脚本失败/预算不足 | 保留错误、已校验部分图、已执行查询和 partial，标明人工接管位置。 |

## 5. 随附资源

- `references/`：图谱 JSON Schema、实体/关系/证据/对齐受控定义。
- `scripts/inspect_corpus.py`：输入盘点与阅读文本导出。
- `scripts/find_evidence.py`：按名称或段落 ID 检索真实原文，用于绑定与修复证据。
- `scripts/validate_graph.py`：结构与逐字证据校验。
- `scripts/query_graph.py`、`run_queries.py`：单条与批量真实查询。
- `scripts/record_change.py`：追加实际操作记录。
- `scripts/finalize_result.py`、`check_result.py`：结果组装与契约/一致性检查。
- `templates/`：结果、查询计划、边界和变更记录模板。
- `examples/`：明确标注的合成输入、图谱、校验和查询示例，不是正式案例答案。
