---
name: literature-knowledge-graph
description: 从科研论文中抽取实体与关系、逐条绑定原文证据并支持图谱查询的文献知识图谱构建工作流。当任务要求把一批论文转成带证据的节点与边、跨篇对齐实体、增量加入新论文、执行图谱查询或交付可复核的结构化图谱结果时使用；单纯摘要、翻译或不需要结构化图谱的问答不使用。
---

# 文献知识图谱构建（Literature Knowledge Graph）

把给定论文语料转成**可查询、每条结论可回溯源文**的知识图谱。最终图只保留规范实体节点；
同一对象的跨篇证据折叠进该节点，不同物理样品/模型实例/数据集/实验条件保持分离。
模型负责有依据的阅读、抽取和判断；校验、查询、来源哈希和结果组装由随附 Python 标准库脚本完成。
脚本从**已加载 Skill 目录**解析，官方路径为 `/skills/weekly-skill`，不从当前工作目录猜测。

## 0. 硬性规则

1. **只写原文真实出现的内容**。不凭领域常识补实体、关系、数值或论文元数据；共现不建直接边。
2. **证据逐字可核**。每条证据含独立 `source_id`、原始 JATS `paragraph_id` 和连续逐字 `quote`；
   不加 `primary:` 等自造前缀，不写 PDF 页码，不跨段拼接引文。
3. **不跨篇误合并**。相同通用术语不等于同一物理样品、模型实例、数据集或实验条件；不同论文的
   条件、样本和数值结果不得合成一个结论。同篇多种文件格式不算跨篇证据。
4. **诚实保留边界**。未报告、无法判断、源内冲突分别记录，不写成事实；查询无命中不表示论文否定该对象。
5. **遵守输出契约**。`/app/output/result.json` 必须含正确 `case_id` 和 `case.json` 中
   `output_contract` 要求的全部字段；字段名不自行改写。
6. **尽早保存部分结果**。完成输入识别后先写诚实的 partial result，再逐步补全，避免预算耗尽无交付。

## 1. 资源定位与输入盘点

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/inspect_corpus.py \
  --input /input --out /app/work/corpus-index.json \
  --export-dir /app/work/corpus
```

随后读取实际文件，而不是依据文件名猜内容：

1. `/input/case.json`：`case_id`、任务要求、`output_contract`（也可能叫 `outputContract`、
   `required_outputs`、`outputs`）。逐项记录字段名、类型和嵌套位置。
2. `/input/task.md`：案例任务与证据边界，查询问题以此为准。
3. `corpus-manifest.json`：两篇论文各自 DOI、标题、作者、来源哈希、许可证。
4. `material.json`：两篇正文段落的汇总索引。
5. `primary-material.json`、`secondary-material.json`：实际正文段落。
6. 可选 `secondary-publisher.xml`：仅用于核对第二篇线性化公式/上下标，不补充未提供的数据。

用 manifest 与实际材料建立 `primary`/`secondary` 映射，DOI/title/authors 属于哪篇就标哪篇。
优先阅读导出的 `/app/work/corpus/primary.txt` 与 `secondary.txt`，其中 `[段落ID]` 就是证据定位。
若盘点脚本没有识别出段落，立即查看真实 JSON 结构并调整阅读方式，不得把“未识别”当作“论文为空”。

识别论文元数据后先写 `/app/work/graph.json`（此时节点和边可为空），立即保存部分结果：

```bash
python3 /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --graph /app/work/graph.json --input /input \
  --status partial --status-reason "抽取与证据核验尚在进行" \
  --out /app/output/result.json
```

## 2. 图谱 schema v2.0

完整约束见 `references/graph-schema.json`，类型与端点定义见 `references/taxonomy.md`。顶层：

```json
{
  "schema_version": "2.0",
  "papers": [
    {"source_id": "primary", "doi": "...", "title": "...", "authors": [], "license": "...", "role": "primary"},
    {"source_id": "secondary", "doi": "...", "title": "...", "authors": [], "license": "...", "role": "secondary"}
  ],
  "nodes": [],
  "edges": [],
  "alignment": []
}
```

### 2.1 证据是基本单元

节点和边均含非空 `evidence[]`。每条证据只定位一篇论文的一个段落：

```json
{
  "source_id": "primary",
  "paragraph_id": "p12",
  "quote": "该段落中的连续逐字短引",
  "mention_type": "self_stated"
}
```

- 节点证据另含 `mention_type`：`self_stated`（作者自述）、`cited_other`（转述他人工作）、
  `review_synthesis`（综述性转述）。边证据不需要该字段。
- 多篇来源就写多条证据；不得只保留一条“代表性”来源。
- 行内公式/上下标若已线性化，按材料文本逐字引用；必要时用 publisher XML 核对并注明。

### 2.2 节点

```json
{
  "id": "n001",
  "type": "method",
  "name": "density functional theory",
  "aliases": ["DFT"],
  "evidence": [{"source_id": "primary", "paragraph_id": "p12", "quote": "...", "mention_type": "self_stated"}],
  "description": "可选，仅写原文支持的事实",
  "confidence": "high"
}
```

`type` 只能是 `researcher | material | method | task | metric | conclusion`。`name/aliases`
保留原文写法，不发明规范名。`confidence = high | medium | low` 表示抽取置信度，不表示证据强度。

### 2.3 边

```json
{
  "id": "e001",
  "type": "uses",
  "subject": "n001",
  "object": "n002",
  "condition": null,
  "evidence_strength": "direct",
  "evidence": [{"source_id": "primary", "paragraph_id": "p12", "quote": "..."}],
  "confidence": "high"
}
```

`type` 只能是 `uses | evaluates | compares | outperforms | achieves | supports | contradicts | measures`。
方向为 `subject → object`，端点类型约束见 taxonomy，不得为凑边而放宽。`outperforms`、`achieves`、
`contradicts` 必须写非空 `condition`；`achieves` 的条件须保留任务和原文数值。
“We used X to compute Y”的主语是被执行的方法/工具 X，句首 We/作者是叙述者，不建
`researcher --uses--> method` 边。

### 2.4 跨篇对齐

```json
{
  "id": "a001",
  "decision": "merged",
  "canonical_id": "n003",
  "node_ids": ["n003"],
  "candidates": [
    {"name": "原文写法1", "source_id": "primary", "paragraph_id": "p3", "quote": "..."},
    {"name": "原文写法2", "source_id": "secondary", "paragraph_id": "s8", "quote": "..."}
  ],
  "basis": "为什么合并、分开或无法判断",
  "confidence": "high"
}
```

- `merged`：最终只保留 `canonical_id`，`node_ids = [canonical_id]`；候选名称全部收入该节点
  `name/aliases`，候选证据全部收入该节点 `evidence[]`，不保留重复候选节点。
- `kept_separate` / `undetermined`：`canonical_id = null`，`node_ids` 列出至少两个保留节点。
- 一条记录处理一组候选；`basis` 必须能在所引原文中复核。

## 3. 抽取流程

### 3.1 逐篇阅读，保留来源

先完整读 primary，再完整读 secondary。按段落记录科研对象、显式关系、指标、条件和结论；
只抽任务涉及且原文真实出现的类型，不为凑齐六类实体而补对象。一次性完成主要判断，
避免逐节点反复调用工具。

### 3.2 实体规则

1. 同一对象在篇内的全称、简称、缩写、大小写变体归入同一节点 `aliases`；同名不同物拆节点。
2. 区分化学材料概念与具体物理样品，区分通用方法与本次模型实例，区分指标定义与数值结论。
3. 数值结论的 `quote` 必须含原始数值和单位，不改写、不四舍五入。
4. 综述/related work 的他人工作标 `cited_other` 或 `review_synthesis`，不冒充本文结果。

### 3.3 关系规则

1. 优先寻找明确关系表达，如“使用/采用”“相比/优于”“在……上评估”“表明/支持”“矛盾”。
2. 共现不建边；需要跨句推理的关系标 `indirect`；方向不确定时不建边，写入不确定项。
3. `compares` 不等于 `outperforms`；后者必须有明确优劣方向及指标/条件。
4. 不同来源、样本或条件下的数值关系分别建边，不合并成统一结论。

### 3.4 增量加入第二篇

- primary 的节点/边编号一经写入不得重排；新增对象从当前最大编号继续。
- 跨篇合并优先保留既有 primary 节点作为 `canonical_id`，把 secondary 的名称与证据追加进去。
- secondary 的新增、合并、冲突和无法判断全部写入 `alignment` 与 `change_records`。
- 合并且证据冲突时不删除任何一方；冲突写入 `evidence_and_boundaries.conflicts`。

在每个批量新增或对齐阶段结束后，把实际操作写入 `/app/work/change-records.json`，每项至少含
`action`、`target_id`、`detail`，对齐操作另含 `alignment_id`。可用 `record_change.py` 追加，
也可一次写入本阶段的操作数组；不要为每个节点单独调用命令，不要从最终图反推操作历史。

证据绑定或校验修复时，可用 `scripts/find_evidence.py` 按名称检索真实段落、按 `paragraph_id`
回读原文，从返回的 `text` 复制连续逐字 `quote`。这是可选的定位辅助，不替代完整阅读，
也不得以检索不到为由臆造段落 ID：

```bash
python3 /skills/weekly-skill/scripts/find_evidence.py --input /input --term "DFT"
```

## 4. 结构与逐字证据校验

把图先保存到 `/app/work/graph.json`，再运行：

```bash
python3 /skills/weekly-skill/scripts/validate_graph.py \
  --graph /app/work/graph.json --input /input \
  --report /app/output/evidence-validation.json
cp /app/work/graph.json /app/output/graph.json
```

该脚本检查字段、ID 唯一性、端点类型、边方向所引用的节点、对齐一致性，并**逐条核对
`paragraph_id` 是否存在、`quote` 是否为该段连续子串**。有任何 error 必须修图后重跑；
不要把未通过校验的图当作完成结果。

success 要求报告 `content_check_complete=true`，即所有声明来源均已识别且全部证据项完成内容核验；
仅结构 `ok=true` 不够。材料未被识别时，报告必须明确说明未覆盖范围。

## 5. 实际执行至少 3 个查询

按 `task.md` 的真实问题选择查询，不机械地制造空查询。默认计划选择实际图中的主要实体、
主要关系和跨篇记录；需要特定名称、路径或邻域时，复制 `templates/query-plan.json` 修改后传入 `--plan`：

```bash
python3 /skills/weekly-skill/scripts/run_queries.py \
  --graph /app/output/graph.json --out-dir /app/output \
  --records /app/work/query-records.json
```

还支持 `nodes/edges/cross-paper/neighbors/path` 及 `--type`、`--name`、`--source-id`、
`--node`、`--from`、`--to` 过滤。每次实际返回均含答案、结果子图、证据和 `undetermined`；
无结果也如实保存，不伪造命中。查询记录绑定当前图谱 SHA-256，图谱任何修改后必须重跑查询。
计划不等于执行结果，任一失败会非零退出。

## 6. 输出 result.json

把未报告、不确定、冲突写入 `/app/work/boundaries.json`（模板在 `templates/boundaries.json`），
案例特有的契约字段写入 `/app/work/extra.json`，然后组装并检查：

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

要求：

1. **先读契约再组装**。字段列表在顶层逐一填写；JSON Schema/嵌套模板按声明路径和类型填写。
   不得把所有契约字段机械塞入 `result`，也不得用自造同义字段替代。
2. `result.graph` 与 `/app/output/graph.json` 内容一致；`result.queries` 至少含 3 个实际执行结果。
3. `sources` 记录实际读取文件及 SHA-256；`change_records` 记录新增、合并、保留分离、冲突及修复。
4. success 必须有至少三个与当前图哈希匹配的真实查询、与当前图哈希匹配且内容覆盖完整的核验报告、
   一致的内嵌图和实际操作记录。最终化失败返回非零，并保留已有非 success 结果，
   或把可能陈旧的 success 降级为含具体错误的 partial；修复后必须重跑两个检查脚本。
5. 状态含义：`success`=全部完成；`partial`=部分完成并说明缺口；`unable`=无可用结果；
   `refused`=超出材料范围或需拒答。非 success 必须有 `status_reason` 和全部契约字段，
   空占位不表示论文否定该内容。
6. 不编造 benchmark 分数、运行状态、软件版本或科学数据。

## 7. 异常处理

| 情况 | 处置 |
| --- | --- |
| 材料缺失 | 明确列出缺失文件；能完成的部分照做，`status=partial`；完全无法完成为 `unable`。 |
| JSON 可解析但段落未识别 | 查看真实结构，调整阅读；不得直接写成“论文为空”。 |
| 某篇无法解析 | 只处理可解析篇，另一篇记缺失；证据校验报告注明未覆盖范围。 |
| 同名实体 | 同物合并、异物分开；证据不足标 `undetermined`，不强行判断。 |
| 关系证据冲突 | 各来源边与结论分别保留，冲突写入 boundaries，不删除不利证据。 |
| 查询无结果 | 返回 `count=0` 与范围说明，不伪造命中，不把无命中当作论文否定。 |
| 脚本报错 | 保留错误并修复输入/图后重跑；失败输出不得标成功。 |
| 预算不足 | 保留已校验的部分图、已执行查询和 partial result，明确可人工接管的位置。 |

## 8. 交付前自查

- [ ] 每条节点/边/对齐候选的 `paragraph_id` 存在，`quote` 已通过逐字校验。
- [ ] 跨篇合并节点保留两篇独立证据，最终图无重复候选节点。
- [ ] 通用术语、不同样品/实例/条件/数值没有被误合并。
- [ ] 关系类型、方向、端点类型与原文一致，必需的 `condition` 完整。
- [ ] primary 编号保持稳定，secondary 的新增/合并/冲突均有变更记录。
- [ ] 任务要求的实体类型、关系类型和查询问题均已覆盖；未覆盖项在边界中说明原因。
- [ ] 至少 3 个查询实际执行，完整输出、答案和不确定项已保存。
- [ ] `result.json` 的 `case_id`、全部 output_contract 字段、状态、边界、来源、变更记录齐全。
- [ ] `evidence-validation.json` 与 `result-validation.json` 均无 error。

## 9. 随附资源

- `references/`：图谱 JSON Schema、实体/关系/证据/对齐受控定义。
- `scripts/kg_common.py`：语料与文本处理共享函数。
- `scripts/inspect_corpus.py`：输入盘点与阅读文本导出。
- `scripts/find_evidence.py`：可选的真实原文检索，用于证据绑定与修复。
- `scripts/validate_graph.py`：结构校验与逐字证据核验。
- `scripts/query_graph.py`、`run_queries.py`：单条与批量真实查询。
- `scripts/record_change.py`：在操作发生时追加实际变更记录。
- `scripts/finalize_result.py`、`check_result.py`：结果组装与契约/一致性检查。
- `templates/`：结果、查询计划、边界和变更记录模板。
- `examples/`：**合成示意**输入、图谱、校验和查询示例，只用于本地验证，不是正式案例答案。
