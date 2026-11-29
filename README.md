# 文献知识图谱构建 Skill

从科研论文构建**带逐字原文证据、可查询、可跨篇对齐、可增量更新**的知识图谱。适用于需要把一批论文转成带证据节点与边的任务；单纯摘要、翻译或不需要结构化图谱的问答不触发。

## 1. 输入与输出

运行输入位于 `/input/`：

- `case.json`：`case_id`、任务要求、`output_contract`。
- `task.md`：案例任务说明。
- `corpus-manifest.json`：两篇论文各自 DOI、标题、作者、来源哈希和许可证。
- `material.json`：两篇正文段落汇总索引。
- `primary-material.json`、`secondary-material.json`：两篇实际正文。
- `secondary-publisher.xml`（可选）：用于核对第二篇线性化公式/上下标。

最终输出：

- `/app/output/graph.json`：schema v2.0 图谱。
- `/app/output/result.json`：`case_id`、全部 output_contract 字段、图谱、至少 3 个实际查询、状态、证据边界、来源和变更记录。
- `/app/output/evidence-validation.json`：结构与逐字证据校验报告。
- `/app/output/result-validation.json`：输出契约检查报告。
- `/app/output/query-*.json`：实际查询的完整返回。

## 2. 环境与依赖

仅需 Python 3 标准库；无 pip 依赖、无网络依赖、无符号链接。脚本从已加载 Skill 根目录解析，
不依赖当前工作目录。在官方评测环境中 Skill 路径为 `/skills/weekly-skill`。

## 3. 一次完整构建与查询

```bash
mkdir -p /app/work /app/output

# 1. 盘点实际输入与 JATS 段落 ID
python3 /skills/weekly-skill/scripts/inspect_corpus.py \
  --input /input --out /app/work/corpus-index.json \
  --export-dir /app/work/corpus

# 2. 阅读实际 case/task/manifest/material，按 SKILL.md 抽取并对齐，写出 graph.json

# 3. 校验结构，并逐条核对 paragraph_id 与逐字 quote
python3 /skills/weekly-skill/scripts/validate_graph.py \
  --graph /app/work/graph.json --input /input \
  --report /app/output/evidence-validation.json

cp /app/work/graph.json /app/output/graph.json

# 4. 批量实际执行至少三个查询；可用 --plan 指定按案例修改的查询计划
python3 /skills/weekly-skill/scripts/run_queries.py \
  --graph /app/output/graph.json --out-dir /app/output \
  --records /app/work/query-records.json

# 5. 自动组装图谱、真实查询、边界、来源哈希与变更记录
python3 /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --graph /app/output/graph.json --input /input \
  --queries /app/work/query-records.json \
  --boundaries /app/work/boundaries.json \
  --changes /app/work/change-records.json \
  --evidence-report /app/output/evidence-validation.json \
  --out /app/output/result.json

# 6. 对照 case.json output_contract 检查，并核对内嵌图与独立图完全一致
python3 /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json \
  --graph /app/output/graph.json \
  --evidence-report /app/output/evidence-validation.json \
  --report /app/output/result-validation.json
```

预算紧张时，可在识别输入后先用空节点/边图和 `--status partial --status-reason "具体未完成原因"`
调用 `finalize_result.py`。它会保留全部契约字段；空数组/空对象表示尚未完成，不表示论文否定该内容。
非 success 状态允许少于三个查询，success 状态不允许。

构建过程中用 `record_change.py` 同步追加 `/app/work/change-records.json`：

```bash
python3 /skills/weekly-skill/scripts/record_change.py \
  --file /app/work/change-records.json --action merge --target-id n003 \
  --alignment-id a001 --source-id primary --source-id secondary \
  --detail "将 secondary 候选的证据与别名并入既有 primary 规范节点"
```

每项至少包含 `action`、`target_id`、`detail`，对齐操作另附 `alignment_id`。可按阶段一次写入操作数组，
不必为每个节点调用脚本。success 必须提供该文件；
禁止把最终图的 `alignment.basis` 反推或复制成操作历史。非 success 可暂时使用带
`record_origin=derived_from_current_graph` 的透明状态摘要。

## 4. 关键方法

| 环节 | 方法 | 可核验保证 |
| --- | --- | --- |
| 输入识别 | `inspect_corpus.py` 盘点真实文件与段落 ID | 不把未识别的 JSON 结构误判为空论文 |
| 实体抽取 | 六类受控实体；区分化学概念、物理样品、模型实例和数值结论 | 不凭常识补对象 |
| 证据绑定 | 每条证据含 `source_id + paragraph_id + quote`；节点另含 `mention_type` | success 要求 `content_check_complete=true`，覆盖所有来源和全部证据项 |
| 证据定位 | `find_evidence.py` 按名称或段落 ID 返回真实原文段落 | 逐字引文来自实际材料，修复校验错误时不臆造段落 ID |
| 关系抽取 | 八类受控关系、端点类型、方向和 `condition`；直接/间接证据分级 | 不把共现、转述或推测当直接证据 |
| 跨篇对齐 | `merged / kept_separate / undetermined`；合并后只留规范节点并折叠全部来源 | 无重复节点，也不误并不同对象 |
| 增量更新 | primary 编号稳定，secondary 只追加或向既有规范节点补证据 | 新增、合并、冲突有记录 |
| 查询 | `run_queries.py` 批量真实执行；nodes/edges/cross-paper/neighbors/path | 返回答案、子图与证据；记录绑定图谱 SHA-256，图修改后必须重跑 |
| 结果组装 | `finalize_result.py` 对照 output_contract，记录实际文件 SHA-256 | 缺字段、旧查询、缺实际变更记录或内容核验不完整时不得标 success；partial 也保留全字段 |
| 输出检查 | `check_result.py` 对照 case.json，并比对独立图、内嵌图及证据报告哈希 | 防止漏字段、错 case_id、旧证据报告和伪造查询记录 |

## 5. 查询接口

```bash
# 按名称查真实原文段落，复制逐字证据或修复段落 ID
python3 scripts/find_evidence.py --input /input --term "DFT"
python3 scripts/find_evidence.py --input /input --source-id primary --paragraph-id p12
# 按类型与来源检索节点
python3 scripts/query_graph.py --graph graph.json --query nodes --type method --source-id primary
# 按名称或别名进行不区分大小写的子串检索
python3 scripts/query_graph.py --graph graph.json --query nodes --name "DFT"
# 检索关系，可选只保留与某节点相连的边
python3 scripts/query_graph.py --graph graph.json --query edges --type outperforms --node n001
# 跨篇共享节点、合并/分离/无法判断记录
python3 scripts/query_graph.py --graph graph.json --query cross-paper
# 邻域与路径
python3 scripts/query_graph.py --graph graph.json --query neighbors --node n001
python3 scripts/query_graph.py --graph graph.json --query path --from n001 --to n005
```

以上简写假设当前目录就是 Skill 根目录；实际评测请使用第 3 节的绝对路径。

## 6. 最小调用示例（合成示意，非正式案例结果）

输入：本包 `examples/` 下的合成两篇材料与 `example-graph.json`。

调用：

```bash
python3 scripts/query_graph.py \
  --graph examples/example-graph.json --query nodes --name "DFT"
```

示意输出（为节省篇幅有省略）：

```json
{
  "query": {"kind": "nodes", "type": null, "source_id": null, "name": "DFT"},
  "count": 1,
  "nodes": [{"id": "n001", "name": "density functional theory", "aliases": ["DFT"]}],
  "undetermined": [],
  "ok": true
}
```

该示例只说明接口，不冒充任何固定案例的实际输出。`examples/example-validation.json` 是合成图的
实际校验返回，`examples/example-query.json` 是别名 `DFT` 的实际查询返回；两者均不属于正式案例答案。

## 7. 失败处理

- 材料缺失：列出缺失项，保留可完成部分，`status=partial/unable` 并写原因。
- 段落未识别：查看实际 JSON 结构，不直接判为空。
- 同名实体：同物合并、异物分开，证据不足为 `undetermined`。
- 证据冲突：各来源结论分别保留，冲突写入 `evidence_and_boundaries.conflicts`。
- 查询无结果：返回 `count=0` 和范围说明，不伪造命中。
- 脚本报错：保留错误，修复后重跑；校验失败不得作为成功结果。
- 最终化失败：返回非零；若输出路径已有 partial/unable/refused 则保留，否则写入含具体错误的 partial。
  若该路径残留旧 success，会将其降级为 partial，避免隐藏本轮失败。

## 8. 适用范围与维护

- 位置字段是组织方 JATS 段落 ID，不是 PDF 页码。
- 不推断材料未提供的图像像素、补充附件、底层临床或实验数据中的数值。
- 当前 schema 版本为 `2.0`；修改字段时需同步更新 schema、校验器、查询器、模板与示例。
- 公共仓库地址见 `GITHUB_URL.txt`。

## 9. 文件清单

```text
SKILL.md                         Skill 本体与执行流程
README.md                        使用与方法说明
references/graph-schema.json     图谱 JSON Schema v2.0
references/taxonomy.md           实体、关系、证据与对齐定义
scripts/kg_common.py             共享语料处理函数
scripts/inspect_corpus.py        输入盘点
scripts/find_evidence.py         按名称/段落 ID 检索真实原文证据
scripts/validate_graph.py        结构、ID、对齐与逐字证据校验
scripts/query_graph.py           单条图谱查询，返回子图、证据与答案
scripts/run_queries.py           批量执行至少三个真实查询
scripts/record_change.py         在操作发生时追加实际变更记录
scripts/finalize_result.py       按契约组装结果、来源哈希和变更记录
scripts/check_result.py          输出契约、图一致性与状态检查
templates/result-template.json   默认结果模板
templates/query-plan.json        可修改的查询计划
templates/boundaries.json        证据边界模板
templates/change-records.json    待执行过程填写的操作记录数组
examples/                        合成输入、图谱、实际校验与查询返回，均非正式答案
GITHUB_URL.txt                   公开作品链接
```
