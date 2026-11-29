# 实体、关系与证据类型定义（schema v2.0）

本文件是 `SKILL.md` 的配套受控词表。抽取时不得自造实体或关系类型。

## 1. 实体类型（node.type）

| type | 中文 | 定义 | 典型例子 | 不应抽取 |
| --- | --- | --- | --- | --- |
| `researcher` | 研究者 | 论文中出现的具体研究者/作者/被引人物 | 具体作者姓名 | “研究团队”“课题组”等无法确定具体对象的泛称 |
| `material` | 材料/对象 | 具体材料、化合物、样品、体系、数据集或生物对象 | MAPbI3、某合金、ImageNet、某细胞系 | “材料”“样品”“数据集”等泛指 |
| `method` | 方法 | 方法、算法、模型、实验流程或计算框架 | density functional theory、某模型架构 | “方法”“算法”等泛指 |
| `task` | 任务 | 任务、问题、应用场景或 benchmark | band-gap prediction、图像分类 | “任务”“问题”等泛指 |
| `metric` | 指标 | 指标、评价度量或物理量 | mean absolute error、形成能、F1 | “性能”“指标”等泛指 |
| `conclusion` | 结论 | 该论文具体报告的结论、发现、主张或数值结果 | 某方法在某任务达到 0.21 eV MAE | 仅属背景或他人工作的陈述 |

实体的粒度必须稳定：化学材料、具体物理样品、实验条件不是天然同一对象。可以合并化学概念，
但不能因此合并样品、样本、数据集划分或数值结论。

## 2. 证据记录（evidence[]）

节点和边均使用 `evidence` 数组。每条证据只指向一篇论文的一个 JATS 段落：

```json
{
  "source_id": "primary",
  "paragraph_id": "p12",
  "quote": "原文中连续、逐字的短引",
  "mention_type": "self_stated"
}
```

- `paragraph_id` 必须逐字使用材料中的原始 JATS ID，不添加 `primary:` 等自造前缀，不写 PDF 页码。
- `quote` 必须是该段落文本的连续子串；跨段内容拆成多条证据，不拼接成假引文。
- 节点的证据项另含 `mention_type`：`self_stated`（作者自述）、`cited_other`（转述他人工作）、
  `review_synthesis`（综述性转述）。边的证据不需要该字段。
- 跨篇合并节点必须保存来自两篇的独立证据；不得只留一条“代表性”证据而丢掉另一篇来源。
- `confidence` 是抽取置信度；`evidence_strength` 是关系证据强度。二者不得混用。

## 3. 关系类型（edge.type）

方向统一为 `subject → object`，端点类型必须满足下表。

| type | 中文 | 语义 | subject 允许类型 | object 允许类型 | condition |
| --- | --- | --- | --- | --- | --- |
| `uses` | 使用 | subject 使用/采用 object；主语是方法或任务，而不是泛称“研究者” | method, task | method, material, task | 无则 `null` |
| `evaluates` | 评估 | method 在 task 或数据集上被评估 | method | task, material | 无则 `null` |
| `compares` | 比较 | subject 与 object 被比较，比较不等于优于 | method, material | method, material | 建议写比较设置 |
| `outperforms` | 优于 | subject 在某指标/条件下优于 object | method, material | method, material | **必填**指标与条件 |
| `achieves` | 取得 | method 取得某 metric 数值 | method | metric | **必填**任务与原文数值 |
| `supports` | 支持 | 一个结论支持/印证另一个结论 | conclusion | conclusion | 建议写支持点 |
| `contradicts` | 矛盾 | 一个结论与另一个结论矛盾 | conclusion | conclusion | **必填**矛盾点 |
| `measures` | 度量 | metric 度量某 task/material 的属性 | metric | task, material | 无则 `null` |

## 4. 关系证据的判断信号

### 直接证据（evidence_strength = direct）

- “We used X to compute Y.”：可建 `uses`；主语是真正被执行的方法/工具 X，宾语是其作用的材料或任务 Y。
  句首的 “We/作者” 是叙述者，不作为 `researcher` 节点连出 `uses` 边。例如
  “We used DFT to compute energies for MAPbI3” 建 `DFT --uses--> MAPbI3`，不建“作者 --uses--> DFT”。
- “Our method outperforms the baseline by 3.2% on ImageNet.”：可建 `outperforms`，
  `condition = "ImageNet top-1 accuracy; difference = 3.2%"`。
- “These results are consistent with the finding of [ref].”：若两个结论节点均真实存在，可建
  `supports`；若[ref]是他文，节点证据须标 `cited_other`，不能伪装成本文实验。

### 间接证据（evidence_strength = indirect）

- 需要跨句推理才能建立的关系，必须标 `indirect`，并在 `condition` 或不确定项中说明推理。
- “可能/或许/推测”等模态词后的关系不得标为确定事实。

### 不建边

- 仅因同段共现而猜测 A 与 B 有关系。
- 综述或 related work 中的他人结果被当成本文直接结果。
- 方向无法确定时，不猜方向；将候选关系写入 `evidence_and_boundaries.uncertain`。

## 5. 跨篇对齐记录（alignment[]）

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
  "basis": "可复核的合并或分离依据",
  "confidence": "high"
}
```

- `merged`：最终图只保留 `canonical_id` 一个节点，`node_ids = [canonical_id]`；候选名称全部进入
  规范节点的 `name/aliases`，候选证据全部进入规范节点的 `evidence[]`。不得再留重复候选节点。
- `kept_separate`：`canonical_id = null`，`node_ids` 列出至少两个仍保留的不同节点。
- `undetermined`：同样保留不同节点，并在 `basis` 说明证据不足，不能强行合并。
- `candidates` 是来源候选记录，不要求其名称成为最终节点 ID；每条仍须通过逐字证据校验。

### 可合并

- 两篇明确指同一化学式/材料概念，或同一任务、指标、方法定义；合并只发生在该概念粒度。
- 同一数据集名称与版本一致，且无证据表明是不同子集或划分。

### 必须分开

- 仅共用通用词，如 “neural network”“DFT”“monolayer”，无法证明同一实例或定义。
- 不同物理样品、样本、数据集划分、实验条件、训练设置或模型实例。
- 同名不同物；不同论文的数值结果不得合并为一个结论。

### 无法判断

- 只有名称，没有足够定义、化学式、版本或上下文，既不能证同也不能证异，标 `undetermined`。

## 6. 别名归一

- 同一对象在同一篇内的全称、简称、缩写、大小写变体归入 `aliases`，例如
  `"density functional theory"` 与 `"DFT"`。
- `aliases` 只记录原文实际出现的写法，不发明规范名称，不把不同对象的名字收进同一节点。
