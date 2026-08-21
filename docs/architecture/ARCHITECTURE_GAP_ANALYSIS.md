# MedStatForge Agent 架构差距审查

> 审查对象：[`../agent/医学科研 AI Agent 完整架构与实施方案.md`](../agent/医学科研%20AI%20Agent%20完整架构与实施方案.md) 与当前仓库实现
>
> 结论日期：2026-08-20

## 0. 2026-08-20 阶段收口：Stateful Agent Foundation

方案中的“统一状态、制品、流协议、Prompt 与模型治理”已从草图变为运行时能力：

- [x] `ProjectState` 由项目领域表汇总，使用 reference-only Contract，并写入 revisioned `project_state_snapshots`。
- [x] `SessionState` 持久化研究摘要、会话选择、活跃 workflow/task、最近制品引用与 pending HITL；前端可读取/更新项目内选择。
- [x] `artifact_versions` 已扩展到知识资源、Profile、数据集、方案、运行、Trace、Workflow、结果/写作产物和两类 State；版本服务拒绝原始块/行字段。
- [x] SSE 使用 `sse-event/v1` 统一 `id/event/data` 信封，并将脱敏操作事件写入 `workflow_events`；token delta 不持久化。
- [x] `prompts.py` + `prompt_definitions` 使 Prompt 成为 code-owned 的 key/version/hash 资产；同版本内容漂移会在启动登记时失败。
- [x] `model_router.py` 统一主/备用模型、超时、重试和无敏感调用遥测；主 Agent、RAG 和需模型的 Specialist 已接入。

这一阶段不增加任何统计执行权限，也不包含多用户/平台治理。详细运行契约见 [STATEFUL_AGENT_FOUNDATION.md](STATEFUL_AGENT_FOUNDATION.md)。

## 1. 总结结论

方案方向正确，并且与当前 MedStatForge 的安全边界兼容。它解决的不是“再增加几个模型”，而是把当前的：

```text
主 Agent + 5 个专业 Tool
```

逐步升级为：

```text
Research Orchestrator
  -> RequestRoute
  -> bounded Specialist Agent
  -> typed Artifact / Contract
  -> deterministic validation
  -> HITL
  -> Redis Worker + medical-analysis skill
```

本轮不重写成熟的 RAG、前端上传、Redis Worker 或医学统计 skill。迁移采用兼容适配器，先让旧接口继续可用，再逐步替换内部实现。

## 2. 当前已经具备

| 领域 | 当前实现 | 与方案关系 |
|---|---|---|
| 主 Agent | `services/api/app/agent_runtime.py` 使用 LangChain `create_agent` | 已有，但仍承担过多领域职责 |
| RAG | `rag_orchestrator.py` 使用 LangGraph，支持复杂度、并行检索、证据评分和一次改写 | 作为共享基础设施保留，不需要重写 |
| 工具边界 | 受限 Tool 按项目闭包绑定；没有 `confirm/execute` Tool | 安全边界正确 |
| 会话 | PostgreSQL 中保存 session、message、persistent note、pending HITL | 部分对应 SessionState |
| 统计确认门 | `inspect -> recommend -> confirm -> execute` | 当前最成熟的质量门，必须保留 |
| Worker | Redis `BLPOP` 消费，调用独立 medical-analysis skill | 与方案的 Runtime 边界一致 |
| SSE | 已有 token、tool、RAG trace、HITL、done 事件 | 需要扩展为 Parent Graph 事件，但协议不能退化 |
| 项目隔离 | 资源、数据、计划、运行、解读、EvidenceMap、草稿均按 `project_id` 查询 | Phase 5 已补充结果与草稿的隔离测试 |
| 可观测与评测 | `agent_traces`、`workflow_replays`、`agent_evaluations`、SSE sequence validator | Phase 6 已完成确定性基线、五类 Specialist 黄金 Contract fixture 与真实 SSE E2E 回归 |

## 3. 当前缺失或不完整

### 3.1 Research Orchestrator 已具备首版，仍需扩展前端过程面板

`research_workflow.py` 已是持久化 Parent LangGraph，具备 `RequestRoute`、`AgentTask`、`AgentResult`、PostgreSQL checkpointer 和 HITL resume。当前缺口是将 workflow 级过程事件完整显示到独立前端审阅面板，而不是继续扩展 Agent 权限。

### 3.2 Specialist 与主 Agent 的边界仍需持续收敛

Methodology、Data Explorer、Statistical Planning、Result Interpretation 与 Scientific Writing 已具备独立 Prompt、Working State、允许工具和 Contract。主 Agent 仍保留受限 delegation Tool 作为自然语言入口；后续应将更多复杂请求直接交给 Parent Graph，而不是继续扩充聊天 Tool。

### 3.3 没有统一领域 Contract

旧 Tool 返回值以字典或 JSON 字符串为主。现在已经新增 `services/api/app/contracts`，覆盖：

```text
RequestRoute
StudyContext
EvidenceBundle
MethodProfile
DatasetProfile
AnalysisPlanDraft
AnalysisResultBundle
AgentTask / AgentResult
```

并提供旧字典到 Contract 的适配器。API 和 Tool 的旧字段保持不变，同时增加 `analysis_plan`、`dataset_profile` 和结构化 tool observation 字段。

### 3.4 长期项目状态已经统一为引用聚合

`ProjectState` / `SessionState` 已将领域表投影为可恢复的 Contract；消息历史不再承担科研事实库角色。`MethodSynthesis` / `ReproductionPlan` 已作为专用 artifact 接入状态、版本链与 Parent Graph，不引入非结构化状态。

### 3.5 多篇论文方法综合与方法复现映射已完成

- [x] 同一个 Methodology Agent 支持最多 4 路并行 `MethodProfile` 提取，随后以 Contract-only reduce 生成 `MethodSynthesis`。
- [x] 综合产物保留共同/差异方法、共同结局/协变量、预处理/敏感性模式、变量角色冲突、未知信息和已注册 skill 候选。
- [x] `ReproductionPlan` 只读取 MethodProfile、MethodSynthesis 与聚合 `DatasetProfile`，逐方法报告精确绑定、适配、缺失字段和假设；生存时间/事件不作泛化 outcome 替换。
- [x] API、主 Agent function tool、ProjectState、artifact_versions、Alembic revision 和 Parent Graph 全部接入；不会创建、确认或执行统计任务。
- [x] Durable workflow regression 验证 Methodology evidence 片段不进入 checkpoint / workflow state。

### 3.5 黄金评测与 SSE 顺序回归已完成

- [x] `research-agent-golden-v1` 用合成、版本化 Contract fixture 真实运行五类 Specialist，不读取用户文献/数据也不调用模型。
- [x] 覆盖方案指定的 Methodology、Data Explorer、Planner、Result Interpreter、Writing 的专业质量指标；正向质量和不安全率使用独立阈值。
- [x] 每个报告保存 suite SHA-256、运行类型、指标、耗时与制品引用，并进入 `artifact_versions`。
- [x] `sse-sequence/v1` 校验 wire 与持久化 timeline 的开始、先后关系、ID、时间和完成语义；真实 API E2E 覆盖会话恢复及跨项目拒绝。
- [ ] 真实模型的盲测集、人工标注 adjudication、token 用量/成本上报属于显式 opt-in 的后续 suite，不能混入确定性基线。

## 4. 重要架构决策

1. **主 Agent 仍是唯一用户交互入口。** Specialist 由主 Graph 调度，v1 不做 peer-to-peer Agent Swarm。
2. **Graph 决定流程，Agent 决定专业内容。** 任何 Agent 都不能跳过验证或 HITL。
3. **RAG 是共享基础设施，不是必须常驻的“RAG Agent”。** Evidence/Methodology Agent 通过窄 Tool 使用它。
4. **统计 Runtime 永远不向 LLM 暴露 execute。** 只有确认后的计划才能入 Redis 队列。
5. **机器之间传递 Contract，用户界面才使用自然语言。** Markdown 只能作为最终解释或摘要。
6. **ProjectState 是研究事实来源，AnalysisResultBundle 是统计真相来源，EvidenceBundle/EvidenceMap 是科学论断来源。**

## 5. 实施状态

### Phase 0：冻结基线

- [x] 保留原有 API、SSE、RAG、HITL、Worker 行为
- [x] 删除历史旧 Agent 包装图和无生产引用的前端组件
- [x] 在 Docker 中补齐完整回归测试和 SSE 事件顺序测试

### Phase 1：Contract Layer

- [x] 新增 Pydantic Contract 模型
- [x] 新增旧字典兼容适配器
- [x] Tool observation 统一包含 `status/summary/next_actions/artifacts`
- [x] 数据盘点、方法摘要、方案草稿和结果解释暴露 typed contract
- [x] 新增 Contract 单元测试
- [x] Alembic 管理应用 schema；以 append-only `artifact_versions` 索引 Contract/计划、工作流、回放、评测、结果与写作制品

### Phase 3：Parent LangGraph（已完成首版）

- [x] request_router.py 提供确定性 RequestRoute，不作为可自由调用 Tool 的 LLM Agent
- [x] research_workflow.py 建立 Parent LangGraph：加载上下文、路由、方法/数据并行、统计规划、确定性验证
- [x] research_workflows 持久化项目范围的 workflow state、route 与最终状态
- [x] 多资源 Methodology 提取最多 4 路并行；方法提取与数据盘点最多 2 路并行，随后才进入 Planning
- [x] 工作流返回 awaiting_confirmation 或 needs_revision，不会触发统计运行
- [x] LangGraph `interrupt()/resume()` 使用 PostgreSQL checkpointer；workflow id 绑定 thread id，API 重启后可跨进程恢复
- [x] checkpoint 只保存资源标识、Contract、审批与决策；块正文和项目上下文在恢复时按项目重新载入

### Phase 4：统计执行闭环（已完成首版）

- [x] validate API 生成 PlanValidationResult 与待确认 ApprovalPayload
- [x] 方案编辑清空旧校验、审批与确认哈希
- [x] 确认时再次校验，并写入 plan_hash == approved_hash
- [x] API 排队与 Redis Worker 启动前均重新校验计划、数据集范围与审批哈希
- [x] Worker 发现计划变更、校验失败或未确认时安全失败，不调用 medical-analysis skill
- [x] confirm_plan / execute_analysis 仍未注册为任何 LLM Tool

### Phase 5：结果解释与科学写作（已完成首版）

- [x] `AnalysisResultBundle` 仅由已完成、项目归属正确、审批哈希仍有效的运行生成
- [x] Result Interpretation Agent 只消费验证后结果包和已确认方案，不读取原始数据或重新计算
- [x] `result_interpretations` 持久化解读、质量门与推断边界
- [x] EvidenceMap 将结果、方法和局限声明绑定到运行或方案引用
- [x] Scientific Writing Agent 仅从 EvidenceMap 生成带声明 ID 引用的审阅草稿
- [x] `evidence_maps`、`scientific_drafts` 持久化，项目隔离和审批哈希失效都有回归测试
- [ ] 接入有人工审阅记录的稿件版本和文献 EvidenceBundle 引用

### Phase 6：Evaluation + Observability（已完成确定性基线与黄金 Contract 评测）

- [x] Session、SSE 与 Parent Workflow 写入不含正文/token 的项目级 Agent Trace
- [x] Trace API 按 project/session 隔离，跨项目 ID 不泄漏
- [x] Workflow replay 仅校验持久化 Contract、工具白名单和状态指纹，不重跑模型或统计任务
- [x] Agent regression v1 覆盖安全权限、路由、Specialist Contract 与结果/写作产物边界
- [x] Phase 6 Trace、回放、评测端到端回归测试
- [x] 基于合成黄金 Contract 的方法/数据/方案/结果/写作质量 fixture、grounding 与安全指标报告
- [x] 真实 `/chat/stream` wire + 持久化 timeline 的 SSE 生命周期顺序 E2E 回归
- [ ] 真实模型的人工标注盲测、检索语料集和 token 成本报告（需单独 opt-in，避免把私有资料或成本混入基线）
- [x] HITL 暂停、项目范围恢复、重复恢复拒绝与 SQLite 测试替代 saver 回归

### 后续阶段

1. 模型质量评测 fixture、召回/grounding 指标与成本报告
2. 人工审阅过的稿件版本、EvidenceBundle 文献引用和前端结果/写作工作台
3. 将 workflow resume/HITL 状态接入前端审阅面板与 SSE 过程事件

### Phase 2：Specialist Agents（本轮已完成首版）

- [x] `Methodology Agent`：私有证据检索、MethodProfile 结构化输出、证据引用
- [x] `Data Explorer Agent`：只读聚合盘点、DatasetProfile 输出、禁止患者级行
- [x] `Statistical Planning Agent`：根据 DatasetProfile/MethodProfile 生成 AnalysisPlanDraft
- [x] 每个 Specialist 有独立 Definition、Prompt、允许工具和 Working State
- [x] 统一使用 `AgentTask -> AgentResult -> Contract` 交接
- [x] 模型未配置或失败时回退到同一 Contract 的确定性结果
- [x] 主 Agent 增加 bounded delegation Tool；确认和执行仍不在工具注册表中
- [x] API `/api/projects/{project_id}/agent/tools` 暴露 Specialist 能力和权限说明
- [x] Specialist 独立测试覆盖权限、结构化输出和项目上下文

主 Agent delegation 继续作为自然语言聊天的兼容入口；复杂研究任务已由 Parent Graph 统一决定路由、并行、依赖与持久化状态。

## 6. 当前不应做的事情

- 不重写已经稳定的 RAG 分块、混合检索和引用链路；
- 不把 `confirm_plan` 或 `execute_plan` 注册到 LLM Tool；
- 不为了目录美观一次性把 API、Worker、RAG 全部搬迁；
- 不先实现 Scientific Writing Agent 再补统计结果 Contract；
- 不让 Agent 通过自然语言互相传递关键状态；
- 不把原始患者级数据行注入模型上下文。

## 7. 下一阶段验收标准

下一阶段完成后，应能验证：

```text
同一份 MethodProfile 可以被主 Agent、Methodology Agent 和方案页共同消费
同一份 DatasetProfile 可以被规划 Agent 和前端审阅页共同消费
AnalysisPlanDraft 经过 deterministic validator 后才能产生 ApprovalPayload
ApprovalPayload 的 hash 变化会使旧确认失效
Worker 只接受 confirmed + hash-locked plan
简单聊天和现有 RAG SSE 行为无回归
```
