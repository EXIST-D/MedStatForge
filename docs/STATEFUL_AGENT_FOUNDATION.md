# Stateful Agent Foundation（ProjectState · SessionState · Artifact · SSE · Prompt · Model）

> 状态：已实施（2026-08-20）。适用范围为单研究者、本地 Docker 部署、项目私有资源；不包含账号、组织、RBAC 或云端治理。

## 1. 状态与事实边界

```text
ProjectRecord + domain tables
        │
        ├─ build_project_state()
        │     └─ ProjectState（只含 ID、哈希、URI、状态、决策）
        │             └─ project_state_snapshots（不可变 revision）
        │                    └─ artifact_versions: project_state
        │
        └─ ResearchSessionRecord + messages
              └─ SessionState（摘要、选择、HITL、活跃 workflow/task、制品引用）
                     └─ artifact_versions: session_state
```

- `ProjectState` 是跨页面、Parent Graph 和 Specialist 共享的项目范围视图；领域表仍是唯一业务事实来源。
- `SessionState` 是会话范围视图，不替代 ProjectState。它保存研究摘要、当前结构化意图、当前资源/数据/方案选择、pending HITL、活跃 workflow/task 和最近制品引用。
- 两个状态对象不含文献正文、分块、原始 CSV 行、患者级数据或模型输入输出。
- `persist_project_state()` 在有意义的领域变更后生成 revision；同一内容哈希不会重复生成项目快照。

## 2. 制品版本化

`artifact_versions` 是 append-only 索引，每个版本记录：`project_id`、类型、制品 ID、版本号、前一版本 ID、canonical JSON SHA-256、原因和 schema version。

当前覆盖的持久制品包括：

- 知识资源、MethodProfile、数据集与 DatasetProfile；
- MethodSynthesis、ReproductionPlan；
- AnalysisPlan、AnalysisRun、导入结果状态；
- RAG Trace、Research Workflow、Workflow Replay、Agent Trace、Agent Evaluation；
- ResultInterpretation、EvidenceMap、ScientificDraft；
- ProjectState、SessionState。

版本服务会拒绝 `chunks`、原始行、`extracted_text` 等禁止字段进入版本索引。原始文件和统计产物仍在项目私有 Docker volume 中，以真实业务表/文件为准。

## 3. 标准 SSE 与操作事件

聊天 SSE 继续兼容既有 `type` 字段，同时每帧新增：

```json
{
  "event_id": "uuid",
  "schema_version": "sse-event/v1",
  "event_type": "rag.progress | agent.tool_call | response.delta | ...",
  "occurred_at": "UTC ISO-8601",
  "project_id": "...",
  "session_id": "...",
  "workflow_id": null,
  "task_id": null,
  "agent_type": null,
  "payload": {},
  "transient": false
}
```

- HTTP 流使用标准 SSE `id:`、`event:`、`data:` 帧；Vue 同时识别新 `event_type` 与旧 `type`。
- `response.delta` 是临时传输事件：浏览器可实时显示，但绝不进入数据库。
- 进度、工具、检索完成、来源计数、HITL 和完成事件按项目/会话写入 `workflow_events`，可用会话 timeline API 恢复，不保存回答正文或文献片段。

## 4. Prompt 与模型路由

`app/prompts.py` 是代码审阅、Git 版本控制下的唯一 prompt 源。每个 `PromptSpec` 有稳定 `key`、显式版本和 SHA-256。启动时 `prompt_definitions` 只追加登记未知版本；如果同一 key/version 的正文被静默改写，API 会拒绝启动，必须显式升级版本号。

模型路由由 `app/model_router.py` 统一提供：

| 角色 | 默认模型来源 |
|---|---|
| orchestrator、methodology、statistical_planning | `AGENT_MODEL` |
| data_explorer、fast_rag、evidence_synthesis | `FAST_MODEL` |
| grade_rag、result_interpretation、scientific_writing | `GRADE_MODEL` |

可通过 `MODEL_ROUTE_<ROLE>` 覆盖主模型，`MODEL_FALLBACK_<ROLE>` 指定一次备用模型。也可以在 Docker `.env` 用 `MODEL_ROUTE_CONFIG_JSON` 为任一角色一次性设置 `model`、`fallback_model`、`timeout_seconds`、`max_retries`、`max_output_tokens`；显式环境变量优先。模型调用会写入 `model_invocations` 的角色、模型、prompt 版本、延迟、状态和错误类别，但不会记录 API key、提示输入、输出、文献正文或患者数据。

## 5. 公开 API

- `GET /api/projects/{project_id}/state`
- `GET /api/projects/{project_id}/state/snapshots`
- `GET /api/projects/{project_id}/sessions/{session_id}/state`
- `PATCH /api/projects/{project_id}/sessions/{session_id}/state`
- `GET /api/projects/{project_id}/sessions/{session_id}/events`
- `GET /api/projects/{project_id}/agent/configuration`
- 已有 `GET /api/projects/{project_id}/artifacts/{type}/{id}/versions`

所有读取/更新都会验证 `project_id` 归属；会话选择外项目资源、数据集或方案返回 422，跨项目会话返回 404。

## 6. 不变的统计安全门

这套状态治理不会扩大 Agent 权限：

```text
inspect -> recommend -> validate -> human confirm -> Redis Worker -> medical-analysis skill
```

`confirm_plan`、`execute_analysis`、R 执行、任意文件写入、包安装、原始患者行均不在 LLM function tool 集合中。LangGraph HITL resume 只恢复工作流审阅，仍不能绕过确认哈希和 Worker 安全检查。
