# 论文式结果报告与图形中文化

更新：2026-08-22。

## 目标与边界

本能力将经过质量门的统计结果整理为可审阅的医学论文式草稿，而不是让模型重新计算数据或自由编造结论。

```text
医学统计 Skill / Worker
  -> ResultBundle（已验证的数值、诊断、制品引用）
  -> Result Interpretation
  -> EvidenceMap（每项声明 -> 结果/方案/文献定位）
  -> Scientific Writing Agent
  -> 写作质量门 -> 预览与 Markdown 下载
```

- **统计事实**仍由受确认方案约束的医学统计 Skill 产生；模型不参与 R 执行、变量选择或数据读取。
- **写作 Agent**只得到 `EvidenceMap`、已确认方案和结果解释的结构化引用性信息，拿不到 CSV、工作簿、原始患者行、原始文献正文或服务器路径。
- **研究者**仍需审阅措辞、研究背景、适用性和未映射的外部证据。该草稿不能替代同行审阅或统计学审阅。

## 两种组成模式

| 模式 | 行为 | 适用情况 |
|---|---|---|
| `academic_llm`（默认） | 经 `scientific_writing` 模型路由生成中文论文式段落，再通过 EvidenceMap 质量门 | 需要更连贯的结果叙述，且部署已配置 `GRADE_MODEL` |
| `deterministic` | 使用同一 EvidenceMap 输出详细、可重复的模板化段落 | 离线、模型超时、模型不可用或希望零生成性措辞时 |

模型模式不是执行授权，也不会改变 ResultBundle。模型调用不可用、返回非 JSON、出现不支持的引用、漏掉实质句引用或触发推断边界时，系统不返回不可信草稿，而是标识原因并保留确定性报告。

默认的 `scientific_writing` 路由使用 45 秒超时和 1,400 token 上限；prompt v3 进一步要求每章 2–4 句、全篇不超过 1,200 个中文字符。对 DeepSeek V4，此路由显式设为 `thinking=disabled`，避免内部推理消耗结构化 JSON 的输出预算；该设置只影响写作，不会改变主 Agent/RAG 的推理策略。部署者可以通过 `MODEL_TIMEOUT_SCIENTIFIC_WRITING`、`MODEL_MAX_OUTPUT_TOKENS_SCIENTIFIC_WRITING` 与 `MODEL_THINKING_SCIENTIFIC_WRITING` 调整，而不会改动源代码或泄露密钥。

## 证据质量门

写作输出必须同时满足：

1. 每个 `[claim-id]` 都存在于当前项目的 EvidenceMap；
2. 每个实质性方法、结果、讨论或结论句至少有一个该引用；
3. 不得引入新统计数值、未确认方法、外部文献事实或因果结论；
4. `EvidenceMap` 本身的每条 claim 均可追溯到 ResultBundle、已确认方案或知识资源定位；
5. 草稿、质量结论、模型路由元信息和下载行为都进入 append-only `artifact_versions`。

下载端点为：

```text
GET /api/projects/{project_id}/writing/drafts/{draft_id}/download
```

它只返回已通过质量门、属于当前项目的 Markdown，不接受浏览器传入的服务器文件路径。

## 网络分析结果的证据适配

`AnalysisResultBundle` 除了常规回归效应外，还会从 **已声明、已导入的结果制品** 中识别网络模块的中心性汇总表。适配器只保留节点名称、`strength`、可选的 `bridge_strength`、结果表定位和已验证诊断；不会读取患者行、相关矩阵或未声明的 Worker 路径。

因此，EvidenceMap 能为强度中心性（最多前三位）、桥接中心性（存在时最多前三位）、样本量/节点比及 Bootstrap 成功率生成可追溯声明。写作 Agent 可以据此输出具体的网络结构结果；若某模块没有合格的声明结果表，仍会明确标为“未提供可引用的汇总结果”，而不是把空结论包装成完整分析。

## 中文图与报告配色

Worker 的完整镜像与快速 runtime overlay 都安装 `fonts-noto-cjk`，R 共享图形函数优先选择 `Noto Sans CJK SC`，将图中的中文节点、标签、标题进行 UTF-8 规范化后再输出。该保证属于容器镜像，完全不依赖 WSL 或 Windows 字体。

最终 Word 报告的正文、标题、表格、页眉页脚与样式统一为纯黑文字，适合白纸打印与论文阅读；图形本身仍允许使用必要的网络边/节点统计编码色。已经生成的历史图不会被篡改，需重新运行以生成修复后的图像。
