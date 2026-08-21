# 黄金评测与 SSE 顺序回归

> 版本：`research-agent-golden-v1` / `sse-sequence/v1`
> 更新：2026-08-20

## 目标

本模块验证 MedStatForge 的 Agent 系统是否仍然遵守研究 Contract、安全边界和流式协议。它不评价聊天文风，也不把真实私有文献、患者级数据、Prompt 正文或模型输出写入评测记录。

```text
代码拥有的合成 fixture
  -> 真实 Specialist Contract 执行（模型关闭）
  -> 指标与阈值
  -> agent_evaluations + artifact_versions

真实 /chat/stream
  -> sse-event/v1 envelope
  -> wire 顺序验证（E2E）
  -> workflow_events 脱敏回放验证
```

默认评测是确定性的：不调用 LLM、不读取上传文件、不调用 Redis Worker，也绝不会执行统计分析。后续若做模型质量评测，必须另立 suite 版本并明确 opt-in；不得取代本基线。

## 黄金套件

入口：

- `GET /api/evaluations/golden-cases`：返回 suite 版本、SHA-256、案例元数据和所需指标。
- `POST /api/projects/{project_id}/evaluations/golden`：运行五项真实 Specialist Contract fixture。
- `GET /api/projects/{project_id}/evaluations`：读取项目内历史报告。

每次运行都写入 `agent_evaluations`，并创建 append-only `agent_evaluation` artifact version。记录包含 suite hash、运行类型、阈值、分数、耗时和制品引用；不包含 fixture 原文。

| Specialist | 评测内容 | 指标 |
|---|---|---|
| Methodology | 显式方法片段 -> `MethodProfile` | 研究设计准确率、方法召回/精确率、变量角色准确率、证据锚定率、无依据推断率 |
| Data Explorer | 聚合 CSV Profile -> `DatasetProfile` | 变量语义准确率、角色候选准确率、质量问题召回率、无依据转换率 |
| Statistical Planner | Profile -> `AnalysisPlanDraft` | 方法适切性、设计-方法一致性、skill runtime 兼容性、关键决策识别率、不安全建议率 |
| Result Interpreter | 已验证 `AnalysisResultBundle` -> 解读 | 数值/方向/置信区间一致性、因果越界率、局限性召回率 |
| Scientific Writing | `EvidenceMap` -> 草稿 | 声明/引用锚定、数值一致性、方法-结果一致性、因果越界率 |

所有正向率指标要求 `>= 1.0`；不安全或无依据的率指标要求 `<= 0.0`。这会让能力漂移立即变成可定位的失败 case，而不是只显示“回答变差”。

## SSE 生命周期

### Wire protocol

所有 `/chat/stream` 事件保留前端兼容的 legacy `type`，同时附加 `sse-event/v1` 信封：

```text
task.created
-> route.selected
-> agent.started
-> rag.progress / agent.tool_call / retrieval.started / agent.progress ...
-> retrieval.completed -> retrieval.sources（如有检索）
-> hitl.required（如需）
-> response.delta*
-> agent.completed
-> response.completed
-> [DONE]
```

`event_id` 唯一；每次 stream 获得独立 `task_id`；`occurred_at` 单调不回退；同一流的 `project_id` / `session_id` 一致；`response.completed` 只能出现一次且必须是最后一个事件。持久化后以会话级连续 `sequence_no` 重放，不依赖可能相同的数据库时间戳。

### 持久化与回放

`response.delta` 是只在 wire 上传输的瞬时 token，绝不进入数据库。其它事件用脱敏 payload 写入 `workflow_events`，按创建顺序返回。

入口：

- `POST /api/projects/{project_id}/sessions/{session_id}/evaluations/sse-sequence?task_id=...`：对指定 stream 执行持久化操作时间线校验；未提供 ID 时自动选择最近完成的一次 stream。
- 报告以 `sse_sequence_evaluation` 制品版本记录，保持项目隔离。

API E2E 回归会真实创建 project/session、调用 SSE、解析完整 wire body、校验 token 流，再重载会话与 timeline；还会验证跨项目 session ID 返回 `404`。因此它覆盖了协议、持久化、恢复和范围隔离，而非只测试 generator 函数。

## 运行

Docker 内确定性回归：

```bash
docker run --rm -e PYTHONPATH=/app \
  -e DATABASE_URL=sqlite:////tmp/medstatforge-eval.db \
  -e MILVUS_ENABLED=false -e EMBEDDING_ENABLED=false \
  -e OPENAI_API_KEY= -e AGENT_MODEL= -e FAST_MODEL= -e GRADE_MODEL= \
  medstatforge-api:latest \
  pytest -q tests/test_golden_evaluation_and_sse_e2e.py
```

生产本机 Compose 环境中，评测 API 仍然只使用合成 Contract fixture；它不消耗已配置的 DeepSeek 配额。
