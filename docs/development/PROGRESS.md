# 工作进度

## 2026-08-22：通用研究管线升级 A–H 全量落地

- 完成通用多文件 `DataBundle`：原子数据集成员角色、连接规则、时间对齐、变量概念映射、安全聚合审计和四项研究者确认。数据包不隐式拼表，审计与 Agent 上下文均不含患者级行或原始 ID 列表。
- 完成 `CompositeAnalysisPlan`：父/子方案、依赖顺序、数据包版本绑定、子方案哈希确认和 Redis Worker 编排；父运行会准确呈现 `completed`、`failed` 或 `partial`，不会用“完成”掩盖子运行失败。
- 完成版本化文献管线：资源解析版本、页级质量、按需 OCR、章节/方法区域、提取器缓存、通用与插件化方法字段、`partial` MethodProfile、多论文 Map/Reduce 综合和保守复现映射。
- 完成断言级证据链：每个字段结论关联支持/反驳 chunk；负向结论固定执行一次当前解析范围内的反证检索，结论以 `supported`、`contradicted` 或 `insufficient` 展示，原文只在用户按需打开时返回。
- 完成 RAG 质量工程：文件哈希去重、相似资源关系、项目索引版本、检索缓存签名、候选索引校验和原子激活；失败候选永不参与查询。新增仅含合成 fixture 的 RAG 金标指标和覆盖多文件/文献/Worker/SSE 的 E2E 回归。
- Vue 工作台新增“数据包与组合方案”工作区、索引版本面板、方法字段与断言证据面板；保持页面不显示患者级数据。
- 验收：隔离 Docker API 完整回归 **106 passed, 5 skipped**；Vue `vue-tsc + vite build` 通过；Compose 中 API、Worker、Web、OCR、Embedding、PostgreSQL、Redis、Milvus 已重建运行；Alembic 当前为 `20260822_14 (head)`。
- 详细交付见 [GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md](GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md) 和 [GENERIC_RESEARCH_PIPELINE_IMPLEMENTATION.md](GENERIC_RESEARCH_PIPELINE_IMPLEMENTATION.md)。

## 2026-08-21：文档信息架构与根目录收口

- 将根目录全部说明性 Markdown 归档至 `docs/`，根目录仅保留面向部署者的 `README.md`；Compose、Docker、服务代码、私有 `.env` 与运行时目录未移动。
- `docs/` 按产品、架构、Agent、功能、开发记录和第三方资产分类，并新增 `docs/README.md` 作为唯一文档导航。
- 新增目标仓库架构档案，明确当前模块职责、未来按 API/Application/Domain/Infrastructure 拆分的边界、迁移门槛和禁止大爆炸重构的约束；本轮不改变任何运行时导入路径。

## 2026-08-21：Skill 驱动的专业统计方案表单

- 统计方案页由固定的“关联分析 / Logistic 回归”表单升级为 server-owned 的模块目录。`analysis_module_catalog.py` 从医学统计 skill 的 registry 与各 `module.yml` 读取真实模块、版本、产物与 readiness，并强制当前 19 个 ready 模块均有对应专用表单定义。
- Vue 新增 `ModulePlanEditor` 与通用但类型明确的 `ModuleField`：支持变量绑定、分类参照、阈值、量表/网络社区映射、嵌套 EFA/CFA、SEM 语法、贝叶斯边白名单/黑名单等专业输入；以干净的临床工作台布局组织研究 Contract、模块目录、专用参数和人类审阅提示。
- 新增项目范围目录 API `GET /api/projects/{project_id}/analysis-modules` 与安全保存 API `PUT /api/projects/{project_id}/plans/{plan_id}/module-form`。服务端以数据集变量摘要约束所有引用，拒绝跨项目资源、未知字段/模块、任意 YAML 或患者级数据；允许研究助手先创建方案草案、研究者随后在页面绑定数据集。
- 保存会生成真实 typed `AnalysisPlanDraft`、确定性校验结果和私有 Skill YAML；不完整设计只以“待补充”草案保存。确认依旧独立调用 `confirm_plan.py`，执行依旧只能由确认哈希匹配的 Redis Worker 发起。
- 验收：隔离 API 容器 **86 passed, 5 skipped**；动态表单/API 定向 **19 passed**；Vue **6 passed**，生产构建通过。详细契约见 [../features/DYNAMIC_STATISTICAL_PLAN_FORMS.md](../features/DYNAMIC_STATISTICAL_PLAN_FORMS.md)。

## 2026-08-20：黄金评测与 SSE 顺序回归

- 新增 `research-agent-golden-v1`：5 个 code-owned 合成 Contract fixture 实际运行 Methodology、Data Explorer、Statistical Planner、Result Interpretation、Scientific Writing Specialist；测试过程不发送用户文献、患者行或 Prompt 正文，也不调用模型。
- 将方案要求的专业指标落地为有阈值的结构化 `EvaluationMetric`：方法设计/召回/精确率/证据锚定、数据变量/角色/质量、方案适切性/运行时兼容/安全、结果数字/方向/CI/因果边界、写作声明/引用/一致性。
- `agent_evaluations` 增加 `suite_sha256` 与 `run_kind`，Alembic `20260820_05` 管理升级；Alembic `20260820_06` 让每个持久 SSE 会话拥有显式、连续的 `sequence_no`，不再依赖同微秒时间戳排序。黄金报告和 SSE 报告均写入 append-only `artifact_versions`，仅保存分数、阈值、ID 与制品引用。
- SSE 协议补齐 `task.created -> route.selected -> agent.started -> ... -> agent.completed -> response.completed` 生命周期；每次 stream 生成独立 `task_id`，长期会话的 sequence audit 默认只验证最近一次流（也可定向 task），保留 Vue 兼容 legacy `type`，并新增 `sse-sequence/v1` wire/持久 timeline 校验。
- 新增真实 API E2E：创建项目与会话、消费 `/chat/stream`、验证 SSE 包络与顺序、重载持久会话/时间线、运行 sequence audit，并验证跨项目 session 拒绝。
- 文档：[../agent/GOLDEN_EVALUATION_AND_SSE_REGRESSION.md](../agent/GOLDEN_EVALUATION_AND_SSE_REGRESSION.md)。

## 2026-08-20：多篇论文方法综合与复现映射（方案第 14/15/57/58 节）

- 实现 `Methodology Agent × N -> MethodProfile[] -> MethodSynthesis`：最多 4 路并行，随后只以 Pydantic Contract 做确定性 Reduce；输出共同/差异方法、结局/协变量、预处理/敏感性模式、冲突、未知项与医学统计 skill 候选。所选文献的检索无命中时，仅在其自身章节块内保守回退，不会误报无方法证据。
- 实现 `ReproductionPlan`：使用 MethodSynthesis、MethodProfile 与只读 DatasetProfile 做变量绑定，区分 `directly_reproducible`、`adapted_methods`、`non_reproducible_methods`；记录 target module、缺失变量、适配原因和假设。映射本身不能创建、确认或运行统计分析。
- 新增 `method_syntheses`、`reproduction_plans` 领域表和 Alembic revision `20260820_04`；两类制品进入 append-only `artifact_versions`、ProjectState 的 ID/URI 聚合、项目范围 API 与主 Agent 受限 function tools。
- Parent Graph 现在按 `Methodology × N || Data Explorer -> MethodSynthesis -> ReproductionPlan -> Statistical Planner` 编排；Map/数据盘点并行，Reduce/变量映射串行。所有 workflow/checkpoint 仅保存 Contract/ID，新增回归确认 `evidence_text` 与文献原句不会落入持久状态。
- TDD：先提交 RED 覆盖 `8d7735d`，再在 `8df596a` 实现首版；新增 workflow 脱敏回归后，隔离 Docker API 全量回归为 **69 passed, 5 skipped**。
- 详细契约、API 和安全边界见 [../agent/METHOD_SYNTHESIS_AND_REPRODUCTION.md](../agent/METHOD_SYNTHESIS_AND_REPRODUCTION.md)。

## 2026-08-20：Stateful Agent Foundation（方案第 3–8 项）

- 完成统一 `ProjectState`：从项目、资源、Profile、数据集、方案、运行、RAG、Workflow、结果和写作领域表构建 reference-only Contract；新增 `project_state_snapshots` 不可变 revision 与状态历史 API。状态和版本索引不保存文献正文、分块或患者行。
- 完成 `SessionState`：会话持久化研究摘要、当前结构化意图、pending HITL、当前知识资源/数据集/方案选择、活跃 workflow/task、最近制品引用；新增项目隔离的 state 读取/选择更新 API，跨项目和越权资源选择均被拒绝。
- 扩展 `artifact_versions` 为全链路 append-only 索引：知识资源、MethodProfile、Dataset/DatasetProfile、Plan、Run、Trace、Workflow、Replay、Agent Trace/Evaluation、结果/写作与两类 State 都记录版本、父版本、canonical hash、原因和 schema version；服务拒绝 raw chunks/rows/extracted text 字段。
- 实现 `sse-event/v1`：SSE 使用 `id/event/data` 帧且向后兼容旧 `type`；对话 token 仅传输不落库，工具/RAG/HITL/完成等脱敏操作事件写入 `workflow_events` 并可按会话恢复 timeline。Vue chat store 已兼容新旧事件协议并会加载 SessionState。
- 实现 code-owned Prompt 版本化：`prompts.py` 的 key/version/SHA-256 在 API 启动同步至 `prompt_definitions`；相同版本的正文漂移会直接失败，避免未审阅的运行时 prompt 修改。
- 实现统一 Model Router：覆盖 orchestrator、五类 Specialist、FAST/GRADE RAG 和 evidence synthesis；支持角色级主模型/一次 fallback、超时、重试、输出上限与无敏感 `model_invocations` 遥测。Docker `.env` 可用 `MODEL_ROUTE_CONFIG_JSON` 为任一角色集中设置策略，显式覆盖变量优先。主 Agent、RAG、Specialist 已接入；不记录密钥、输入、输出或私有文献正文。
- Worker 启动同样经过 Alembic forward-only gate，避免 API/Worker 并发启动时旧 schema 消费已排队的研究任务；开发期新增内部 Worker runtime overlay，仍完全使用 Docker 中的 Python/R/skill，不读取 WSL 依赖。
- 按 TDD 新增 `test_stateful_agent_foundation.py`，先在缺失持久化模型时确认 RED 并提交 `5667eb2`；实现后隔离 API 完整回归为 **65 passed, 5 skipped**，API Python 编译和 Vue Docker 生产构建均通过。Compose 已实测重建并运行，PostgreSQL 当前 revision 为 `20260820_03 (head)`。
- 新增 [../architecture/STATEFUL_AGENT_FOUNDATION.md](../architecture/STATEFUL_AGENT_FOUNDATION.md)，并更新项目结构与架构差距审查。

## 2026-08-18：Agent Phase 6 评测、回放与可观测性基线

- 新增持久化 `agent_traces`：同步会话、SSE 会话和 Parent Research Workflow 均写入项目范围的操作 Trace。Trace 只保留节点、工具名、状态和简短步骤信息，主动剔除 token、回答正文、文献摘录和原始数据。
- 新增 `/api/projects/{project_id}/agent-traces` 查询接口，按项目与会话隔离；跨项目 trace ID 返回 404。
- 新增 `workflow_replay.py` 与 `workflow_replays`：工作流回放是 `deterministic_validation_only`，只复核已持久化 RequestRoute、MethodProfile、DatasetProfile、AnalysisPlanDraft、观察到的工具和状态 SHA-256，不重新调用 LLM、RAG 或 Redis Worker。
- 新增版本化本地 Agent 回归评测集 `agent-regression-v1` 与 `agent_evaluations`。当前基线覆盖确认/执行权限、Specialist 工具边界、方法/数据路由、Contract 声明以及结果/写作 Agent 的产物只读边界；它不消耗外部模型费用。
- Phase 6 新增 3 条端到端 API 回归。隔离容器完整回归：`56 passed, 5 skipped`。
- 下一步：引入可选的模型质量评测 fixture（黄金文献/结果答案、证据召回与错误率）、前端 Trace/评测面板，以及 LangGraph checkpointer 的 `interrupt()/resume()`，但这些都不能扩大 LLM 的统计执行权限。

## 2026-08-18：Agent Phase 5 结果解释、EvidenceMap 与科学写作

- 新增 `AnalysisResultBundle -> ResultInterpretation -> EvidenceMap -> ScientificDraft` 的受约束产物链路；统计结果唯一来自 Redis Worker 已导入的 `analysis_results.json`，不会由 API、Agent 或前端重算。
- 新增 `scientific_outputs.py`：在结果包生成时重新验证运行完成状态、项目/数据集归属、确定性方案校验与 `plan_hash == approved_hash`。运行未完成、跨项目访问或审批哈希失效均被拒绝。
- 新增 Result Interpretation Agent 与 Scientific Writing Agent。两者有独立 Prompt、允许工具、`AgentTask -> AgentResult -> Contract` 输出；前者只读取验证后的结果包与已确认方案，后者只读取 EvidenceMap 和写作要求。
- 新增 `result_interpretations`、`evidence_maps`、`scientific_drafts` 持久表，以及结果包、解读、写作草稿 API。草稿仅使用 EvidenceMap 内的声明 ID 引用，不允许自行添加数值或将关联性升级为因果结论。
- 主 Agent 增加只读的 Result Interpretation delegation Tool；它只接收应用层已复核过的结果包，`confirm_plan`、`execute_analysis`、R 执行、安装依赖与患者级数据仍不在任何 LLM Tool 中。
- 容器内 TDD：新增 5 条 Phase 5 端到端 API 回归，覆盖完成运行、项目隔离、审批哈希失效、解读持久化和 EvidenceMap 受约束写作。完整 API 回归为 `53 passed, 5 skipped`。
- 下一阶段为 Phase 6：Evaluation / 回放 / 可观测性，包括 artifact 版本化、运行与 Agent trace 关联、RAG/Agent 评测集、SSE 顺序测试，以及 LangGraph checkpointer 的 interrupt/resume。

## 2026-08-18：Agent Phase 3/4 Parent Graph 与统计执行闭环

- 新增 request_router.py：将简单聊天、RAG 问答、方法提取、数据盘点和研究工作流映射为 typed RequestRoute，Router 不拥有 Tool 权限。
- 新增 research_workflow.py：Parent LangGraph 实现 load_context -> route -> (methodology || data_explorer) -> statistical_planning -> deterministic validation；多资源方法提取最多 4 路并行，方法与数据并行后再汇合规划。
- 新增 research_workflows 数据表和研究工作流 API，持久化项目范围的请求、路由、Contract 状态与 awaiting_confirmation/needs_revision 状态。
- 新增 plan_validation.py 和 validate API：只读确定性校验会生成 PlanValidationResult、ApprovalPayload 与规范化计划哈希。
- 方案编辑会清除历史校验、审批和确认哈希；确认、API 排队、Redis Worker 启动均重新检查 confirmed + valid + plan_hash == approved_hash。不满足时 Worker 安全失败，绝不调用统计 skill。
- 知识入库在 Milvus 暂不可用时改为完成并显式降级为词法检索，不再将已持久化的分层块误报为上传失败。
- 隔离 API 容器回归：47 passed, 5 skipped。跳过项为需要完整源码挂载的静态容器检查，不是业务失败。
- API 与 Worker 已强制重建并运行。Worker 本轮使用 Dockerfile.runtime 覆盖已验证的内部 R Worker 基镜像，不读取宿主机依赖；Dockerfile.r 保留为干净环境的完整可复现构建路径。

## 2026-08-18：Agent Phase 2 Specialist 拆分

- 审阅 `../agent/医学科研 AI Agent 完整架构与实施方案.md`，确认采用兼容迁移，不重写成熟 RAG、SSE、Redis Worker 和统计确认门。
- 新增 `services/api/app/specialist_agents/`：Methodology Agent、Data Explorer Agent、Statistical Planning Agent。
- 每个 Specialist 具备独立 Definition、Prompt、允许工具、`SpecialistWorkingState`、`AgentTask`/`AgentResult` 和结构化 Contract 输出。
- 主 Agent 新增 bounded delegation tools；`confirm_plan`、`execute_analysis` 仍未注册给 LLM。
- 模型可选：使用对应模型环境变量做 Pydantic structured output；未配置或失败时回退到确定性 Contract，不阻断本地部署。
- API `/api/projects/{project_id}/agent/tools` 现在同时返回工具注册表和 Specialist 能力清单。
- 容器内回归测试：`28 passed, 5 skipped`；Compose API 已重建并运行。
- 当前尚未建立 Parent LangGraph；下一阶段实现 RequestRoute、并行/串行依赖、持久化 workflow state 和 Plan Validator。

## 2026-08-10

- 项目正式命名为 `MedStatForge`（Med + Stat + Forge）：将文献、方法和数据锻造成可执行分析。
- 完成 SuperMew 与 medical-analysis-orchestrator 的只读探索。
- 与用户确认：首版单研究者本地部署、私有知识库、通用医学统计场景、前后端分离、主 Agent + 专门 Agent/Tool、表单化方案编辑与审阅。
- 当前开始整理 MVP 规格；尚未修改任何业务代码或两个源项目。
- 形成 `../product/MVP_SPEC.md`：明确 Agent+RAG 双引擎、三种入口、知识资源类型、MethodProfile、表单化方案、Worker 隔离、WSL2+Docker 基线、MVP 范围与验收标准。
- 形成 `TASK_PLAN.md`、`FINDINGS.md`、`PROGRESS.md` 作为后续持续迭代的规划记忆；后续已统一归档在 `docs/development/`，未修改 SuperMew 或医学 skill。
- 新增 `../architecture/PROJECT_STRUCTURE.md`：给出前端、API、编排、RAG 核心、Worker、医学 skill 适配器、基础设施、测试和 Docker Compose 的带注释代码框架与技术栈。

## 2026-08-11

- 开始实现阶段：规划文档已迁移到 WSL `/home/exist/workspace/MedStatForge`，Git 已在 `main` 分支初始化。
- Docker 已拉起 PostgreSQL 与 Redis；首次 API 镜像构建受 Docker Hub OAuth 网络超时影响，改用本机 Python 先完成 TDD 验证。
- 新建 venv 的 PyPI 安装同样超时，下一步复用现有 SuperMew 虚拟环境进行只读测试验证。
- 已完成 RED→GREEN：`services/api/tests/test_api.py` 覆盖项目创建、私有文本资源、检索、方案确认与受控运行创建；Docker 容器内与 WSL 测试解释器均通过。
- Docker Compose 已启动 API、Worker、PostgreSQL 和 Redis；`http://127.0.0.1:8000/health` 返回健康状态。
- 新增隐私安全 CSV 盘点端点：仅输出行列数、变量名与缺失汇总，不返回患者级数据；3 条 API 工作流测试均通过，并已在 Docker 重建后验证健康检查。
- 新增真实知识资源上传：文本、Markdown、CSV、R/Python 文件会保存在 Docker 项目卷的 `projects/<project_id>/resources/` 下，并进入项目范围内检索；4 条 API 测试通过。
- 开始全量开发阶段：确认现有运行中容器为旧镜像，缺少 `pypdf` 等新依赖；后续验收将使用重建后的镜像，避免误报验证状态。
- 已用 SQLAlchemy 建立 PostgreSQL/SQLite 兼容的持久化模型：项目、资源、章节块、MethodProfile、数据集、方案与运行状态均已脱离进程内内存。
- 已实现 PDF/DOCX/XLSX 文本提取和章节化块；资源原文件以项目路径写入 named volume，块级引用用于 MethodProfile 和检索返回。
- 已接入 Redis 队列、Worker 状态回写、医学 skill 子进程适配（inspect/recommend/confirm/execute）；未确认方案仍会被 skill 拒绝。
- 已加入 Milvus 稠密检索、项目内 BM25 及 RRF 融合；服务未就绪或依赖不存在时返回 `lexical_fallback`，不伪造混合检索。
- 已加入 Vue 3 工作台和 R 4.4 Worker Dockerfile；Milvus/etcd/MinIO 已在 Compose 内启动并且 Milvus Proxy 就绪。
- API 回归测试在独立 SQLite 临时库通过：7 tests OK。完整 Docker API/Worker/Web 重建正在受外部 Python/Node 镜像依赖下载阻塞，旧运行容器不作为本次实现的验收依据。
- 已增加主研究助手的受控路由：检索、盘点和建议可由自然语言触发；任何“直接执行”请求都会路由到方案审阅，不能绕过确认。当前 API 回归为 8 tests OK。
- 真实 Docker API 验证：成功上传医学论文 PDF，提取 57 个章节块、生成 11 条 MethodProfile 证据，并以 `hybrid` 模式获得 9 个检索命中；DOCX 和 XLSX 也分别成功生成 2 与 1 个章节块。
- 真实 Redis Worker 验证：合成队列任务完成 `inspect → recommend`，持久化 8 个产物；重新推荐后确认运行时 Python/R 自动装包均为 `false`。
- 真实 confirm 验证：人工补齐合成数据的描述性分析方案后，skill 的 `confirm_plan.py` 返回 confirmed。真实 execute 到达 R 环境检测后安全失败（当前 Worker 未含 R 4.3+）；失败运行和已产生的审计产物已持久化，未导入或伪造统计结果。
- 隔离改造：medical-analysis skill 已作为项目内 `integrations/medical-analysis-skill` 快照复制进 Worker 镜像；容器内确认存在 `/opt/medical-skill` 且没有宿主机 skill 挂载。剔除了 Windows `.r-library` DLL，避免误把宿主二进制作为 Linux 依赖。
- 容器内 API 回归已升级为 10 tests OK；验证镜像内含 `/opt/medical-skill`，且没有宿主机 skill 挂载。
- 修复真实 Milvus 主键不兼容：保留业务 UUID 为 `chunk_id`，以确定性 signed-int64 作为 Milvus 主键；通过 Web 同源代理实测 `hybrid` 检索返回章节证据。
- Web 端改为仅暴露 `127.0.0.1:5173`；Nginx 通过 Compose 私有网络转发 `/api/` 至 API，API 的 `8000` 不再暴露给宿主机。浏览器验收已确认项目列表可经同源代理加载。
- 真实隔离链路再次验证：`recommend` 完成并持久化 8 个产物；表单映射后的 Skill 配置可以经 API 内置 skill 快照确认。一次执行预检还发现并修正了错误地将 `inspect` 放入可执行 R 模块列表的问题。
- 新增 `services/worker/Dockerfile.r`：R 4.4、Python、医学 skill 和核心 R 包均在镜像构建期安装，运行时不使用宿主机环境。完整镜像已实际构建并确认 `/opt/R/4.4.2/bin/Rscript`、`ragg` 与 `/opt/medical-skill` 可用。
- 全链路真实执行验收：90 行模拟队列数据通过已人工审阅/确认的 `descriptive + logistic-regression` 方案，Redis Worker 完成 R 4.4.2 执行；运行 `eda38995-bd6f-4932-935f-e1aca462fea8` 导入 `descriptive` 与 `logistic-regression` 结果并登记 55 个可审计产物（含 DOCX 报告和图形 QA）。
- 默认 Compose Worker 已切换为完整 `Dockerfile.r`。新增 `scripts/bootstrap-internal-images.sh`：首次构建项目内部 Canonical Ubuntu 与 Node 基础镜像，已存在则复用；业务运行不调用 WSL/宿主机的 Node、Python、R、skill 或 R library。
- API 增加项目级运行历史端点；容器内 API 回归升级到 11 tests OK。Vue 工作台重开项目时会读取持久化的运行、已导入结果和产物数量，成功执行不再把 skill 原始日志作为主提示。
- Docker 构建器在一次“强制刷新基础镜像”后对重复 Worker 构建出现无输出等待；已停止仅由本次命令产生的孤立 BuildKit 进程，现有已验证运行栈未受影响。Bootstrap 脚本已改为复用存在的内部镜像，避免日常开发触发该网络等待。

## 2026-08-12

- 用户授权进行 SuperMew 等级的通用 RAG 升级：LangChain 解析/清洗/三级分块、BGE-M3、Milvus 原生稀疏检索与混合召回、Auto-merging、Rerank、模型驱动的纠错 RAG、HITL、Trace。
- 已完成两边实际代码审计：MedStatForge 当前为固定 1200 字符块、128 维哈希向量、Python BM25 与规则 MethodProfile；SuperMew 已实现上述完整通用策略。将以独立适配层迁移，避免直接耦合 SuperMew 的用户/会话模型。
- 已启用文件化计划、TDD 和 Docker 隔离规范。用户提供的 DeepSeek 凭据将仅在需要真实模型验收时通过运行时环境变量注入，绝不持久化。
- 已完成通用 RAG 代码升级：PDF/DOCX/XLSX/HTML 的 LangChain Loader 优先解析与后备解析、Unicode NFC/控制字符/零宽/BOM/PUA/孤立 surrogate 清洗、L1(2400/400)→L2(1200/200)→L3(800/100) 递归块，以及文件/类型/页码/层级/父根/索引元数据。
- 已完成版本化 Milvus collection：1024 维向量、中文 analyzer、服务端 BM25 sparse 向量、Dense+Sparse 原生 Hybrid Search、RRF、L3 召回候选池 30、两级 Auto-merging、可选 HTTP Rerank 及显式降级 Trace；真实 Milvus 插入后 Hybrid Search 已返回带页码的命中。
- 已实现 `knowledge/reprocess` 与 `knowledge/reindex`：前者保留用户原始私有文件、仅重建派生分层块；后者只索引 L3。容器内 API 回归扩展至 22 项全部通过。
- 已实现 FAST_MODEL/GRADE_MODEL 的复杂度判断、2–4 子问题并行召回、一次 Step-back/HyDE 改写、结构化证据评分和 HITL 恢复。使用用户提供的凭据做了一次临时容器调用，DeepSeek Flash 返回 JSON 成功；凭据未写入磁盘、日志或 Git。
- 前端右侧知识检索面板已显示 RAG Trace（召回、层级合并、rerank、模型、置信度、耗时）与澄清/范围选择后的恢复输入。
- 新增独立 `embedding` Docker 服务，设计为专有 bge-m3/PyTorch 镜像与 Docker named cache。两种构建路径均在外部依赖下载阶段 64 秒无输出超时；未将该服务假报为运行成功。API 在此期间安全以哈希向量回退，Trace 显式记录该状态。

- 最终验收：Vue 工作台镜像重新构建并重启成功；独立容器 API 全量回归为 23 tests OK；真实 Milvus native Hybrid 检索验证已在 Compose 私有网络完成，返回 2 个命中并保留页码。当前 Git 工作区干净。

## 2026-08-12：独立 Embedding 激活

- 诊断确认：Docker 容器访问清华 PyPI 会 TLS EOF；阿里云 PyPI 可稳定下载通用依赖，ModelScope 可提供 BGE-M3 的配置/分词器。`torch==2.6.0+cpu` 在国内 PyPI 中不可用，因 Transformers 安全加载 `.bin` 权重要求 PyTorch 2.6+，最终通过 PyTorch CPU wheel 源安装。
- 已实际构建并验证隔离依赖层：`torch 2.6.0+cpu`、`sentence-transformers 3.4.1`。正式 `medstatforge-embedding:latest` 只依赖 Docker 镜像层与 Docker named volume，没有宿主机解释器、包或模型挂载。
- 模型提供方使用 ModelScope `BAAI/bge-m3@master`，仅缓存 SentenceTransformers 必需配置、tokenizer 与 `pytorch_model.bin`，跳过 ONNX/图片资产。`pytorch_model.bin`（2,271,145,830 bytes）已完整持久化于 `medstatforge_embedding_model_cache:/models`。
- 已发现并修复手工升级镜像遗留临时 Cmd 的问题：Compose 现固定执行 `python entrypoint.py`。`embedding` 健康检查已通过；真实 `/embed` 返回 `BAAI/bge-m3` 的 1024 维单位范数向量，首次推理约 26 秒。
- 已用独立 API 容器（只挂载项目源码，不挂载任何宿主 Python 环境）经 `medstatforge_default` 私网调用 embedding 服务；`app.rag_embedding.embed` 返回 `bge_m3_service` 和 1024 维单位向量。完整 API 镜像重建仍受 BuildKit 无输出等待影响，已停止该孤立构建；不影响已启动且已验证的 embedding 服务。

## 2026-08-13：新版 RAG 全栈部署

- 用户要求完成完整 API/Web 容器重建与新版 RAG 默认链路闭环。已确认 `medstatforge-api:latest` 已于本轮开始前构建完成，镜像内包含 1024 维 BGE、L1/L2/L3 和 `medstatforge_chunks_v2` 新 collection。
- 直接运行镜像内完整单测时，5 个 Dockerfile/Compose 静态检查因测试设计需要 `/repo` 源码目录而失败；这不是 API 业务回归。后续回归将以只读项目源码挂载的隔离测试容器运行，避免将测试路径问题误判为镜像问题。
- 已以 `--no-build --force-recreate` 启动 PostgreSQL、Redis、etcd、MinIO、Milvus、embedding、API 和 Web；API 镜像 digest 为 `sha256:fd83fa0d…`，内部确认具有 1024 维、L1/L2/L3 与 `medstatforge_chunks_v2` 实现。
- 完整 API 回归在隔离测试容器中通过（28 tests OK）；测试只读挂载仓库以满足 Compose/Dockerfile 静态检查，不使用宿主机解释器或依赖。
- 已用 `http://127.0.0.1:5173` 的同源 `/api` 完成真实闭环：创建项目 `bec4e963…`、入库统计方法资源、索引 34 个 L3 叶块（0 failures）、查询获得 8 条结果；Trace 为 `native_hybrid`、`bge_m3_service`、1024 维、candidate_k=30、leaf_retrieve_level=3，耗时 311ms。
- Web 镜像已从当前 Vue 源码重新构建并强制重建容器；浏览器入口 `http://127.0.0.1:5173` 返回 200，容器内 Web→API 私网健康检查成功。新版 RAG 现为默认全栈路径。

## 2026-08-13：会话型主 Agent 升级

- 用户授权升级 Agent 通用策略：LangChain `create_agent` 主对话、模型驱动工具选择、会话记忆、SSE、统一 LangGraph 编排、会话级 HITL 与专业 Agent 合约。
- 已对照 SuperMew 运行时确认其基线为 LangChain 1.2.13、LangGraph 1.1.3、LangChain OpenAI 1.1.11；MedStatForge 当前 API 镜像没有 LangGraph/OpenAI adapter，升级会将这些依赖显式纳入隔离 API 镜像。
- 安全决策：LLM 工具集合只能读取私有证据、读取聚合数据盘点、生成 MethodProfile、创建草案和解释已导入结果。`confirm` 与 `execute` 不注册为 Agent 工具，仍由表单化人工确认与 Redis Worker 控制。
- 已实现并单测：`research_sessions` / `research_messages` 持久表、自动会话标题、有限历史与研究笔记、会话级 pending HITL；主 `StateGraph` 的 `prepare_context → agent_turn → finalize` 节点统一承载每轮对话。
- Agent 启用时由 LangChain `create_agent` 注册五个受限工具：私有知识检索、聚合数据盘点、MethodProfile、方案草案、已导入结果解释；工具返回固定 `status/summary/next_actions/artifacts` 合约，单轮默认最多三次调用。确认与执行严格不在工具集内。
- 通用 RAG 已重构为 LangGraph：`classify_complexity → parallel_sub_agents(最多4) → evidence_grade → rewrite_once(最多1次) → finalize`；现有 RAG Trace 字段保持兼容。
- SSE 端点现按主图节点生成 `agent_step`、`tool_call`、`trace`、`hitl_request`、`content`、`[DONE]` 事件，并在完成后持久化助手消息与 pending state；Vue 工作台已接入会话加载、消息恢复、SSE 实时过程和会话级 HITL。
- 已在新隔离 API 镜像中验证兼容锁定组合：`langchain 1.2.13`、`langchain-core 1.2.20`、`langgraph 1.1.3`、`langgraph-checkpoint 4.0.1`、`langgraph-prebuilt 1.0.8`，`create_agent` 与两张 LangGraph 图均能加载；完整 34 项 API/RAG 回归通过。Vue 生产构建通过。
- 本轮 API 镜像重建由于依赖层完整重装耗时约 7 分钟，已改为后台导出；待导出完成后强制重建 API/Web 容器，并用同源 SSE 路径做最终验收。
- 最终容器验收完成：新 API/Web 镜像已标记为 Compose 默认 `latest` 并强制重建；Compose 中 API、Web、embedding、PostgreSQL、Redis、Milvus 全部运行。隔离 API 容器回归 34 tests OK，Vue 生产构建 OK。
- 同源真实会话验收完成：`http://127.0.0.1:5173/api/.../chat/stream` 返回 200，包含 `agent_step`、`tool_call`、`token`、`trace`、`[DONE]`；检索实际走 `bge_m3_service`、1024 维、Milvus native hybrid。未注入或持久化外部模型密钥，因而此验收使用确定性安全回退；配置运行时密钥后同一图将启用 `create_agent`。

## 2026-08-13：前端工作台重构

- 用户授权将当前单页 MVP 重构为可维护的 Chat、知识库、Sidebar、History、Trace 组件与 Pinia Store；默认主题从暗色切换为亮色临床研究档案风格。
- 重构同时升级后端为真实知识入库任务：前端将展示上传、旧版本处理、解析/三级分块、父级块入库、BGE-M3 + Milvus Hybrid 索引的实际阶段，而不是以模拟进度代替。
- 阶段 16 已完成：Vue 单体 `App.vue` 已收敛为编排壳，前端按 Sidebar、Chat、知识库、数据、方案、运行记录、RAG Trace 拆分；Pinia 分为 workspace / researchChat / knowledge 状态域。默认亮色主题使用可读的中文系统字体栈，保留可选深色切换。
- 知识库上传改为持久化入库任务：上传请求快速返回，后台线程在真实文件保存、旧版本策略、解析与 L1/L2/L3 分块、父子块和 MethodProfile 持久化、BGE-M3 + Milvus Hybrid 索引边界依次更新进度。资源列表展示页数、层级块数、Hybrid 索引状态，并可展开查看 L3 块。
- 对话升级为统一消息骨架：研究者消息右对齐，助手消息左对齐且带身份栏、SSE 工具/检索过程、持久化来源元数据与可跳转知识资源引用；右侧 RAG 面板显示检索策略、候选池、层级、重排、模型、置信度、耗时与当前来源。
- 验证：Docker 内 Vue 生产构建通过；知识入库异步 API 测试通过；Web 同源 `/api/projects` 代理可用。API 依赖层完整重建仍会在 Docker BuildKit 产生无输出等待，因此新增 `services/api/Dockerfile.runtime`，以已验证内部 API 镜像为基础只覆盖应用代码，并已用于重建运行中 API；不挂载或调用宿主机运行时。

## 2026-08-13：SuperMew 前端基线复刻

- 根据用户人工检查反馈，重新逐文件审计 SuperMew 前端：侧栏、历史会话抽屉、聊天区、消息/思考/检索详情、右侧知识脉络、知识库统计/文档表/快速入库/进度折叠和文档行状态均已纳入 MedStatForge 前端基线。
- MedStatForge 现在以 SuperMew 同类玻璃拟态 shell、侧栏与聊天布局作为界面骨架，保留默认亮色；产品名称、医学统计页面、项目隔离与私有数据语义保持 MedStatForge 自身实现。
- 知识库页已改为 SuperMew 的“统计卡片 + 文档表 + 快速入库”版式。上传文件后可见选择态、阶段数量、可折叠阶段列表、每步进度条和解析/三级分块/混合索引说明；文档表显示文件、片段数量和可检索状态。
- 修正原实时状态缺口：知识入库后台作业不再把所有阶段置于同一事务；上传、旧版本策略、解析、父级块入库、向量/Hybrid 索引均在各自提交后更新持久任务。实际轮询验证已观察到 `cleanup running → parent_store completed / hybrid_index running → completed` 状态变化。
- 验证：SuperMew 基线页面 Docker 生产构建通过；隔离 API 12 tests OK；Web 容器已重建，入口继续为 `http://127.0.0.1:5173`。

## 2026-08-19：持久 HITL 与 Alembic 收口

- Parent Research Workflow 已从“工作流结果 JSON 持久化”升级为真实 LangGraph `interrupt()` 暂停；每个 `research_workflow` 以固定 `thread_id` 写入 checkpointer，可由 `POST /api/projects/{project_id}/workflows/{workflow_id}/resume` 在 API 进程重启后恢复。
- 正式 PostgreSQL 部署使用 `langgraph-checkpoint-postgres` 的 `PostgresSaver`；SQLite 只在隔离测试时使用模块级 `MemorySaver`。生产环境绝不静默降级为内存 checkpointer。
- 设计并验证了数据边界：checkpoint/workflow state 只保存问题、项目/资源 ID、路由、Contract、校验、审批与人工决策；原始文献块、RAG 正文和患者行不会进入 checkpoint。恢复时重新从项目范围读取受限运行时上下文。
- 恢复 `approve` 仅将状态推进到 `ready_for_plan_confirmation`，仍必须经过既有 `confirm` 和哈希锁定后才能进入 Redis Worker；`revise/cancel` 不会触发执行。
- 移除应用层 `Base.metadata.create_all()` 初始化，API 启动改为 Alembic forward migration。新增 legacy adoption baseline 与 `artifact_versions` 迁移；PostgreSQL 使用同一事务连接的 advisory lock 防止并发 API 启动同时迁移。
- 新增 `artifact_versions` append-only 版本索引与查询 API；已接入分析方案、Research Workflow、Workflow Replay、Agent Evaluation、结果解读、EvidenceMap、科研写作草稿。每条记录保存 canonical JSON 哈希、版本号与父版本，不保存原始患者数据。
- 新增持续回归 `test_durable_workflow_and_migrations.py`：验证 HITL 暂停/恢复、跨项目隔离/重复恢复拒绝、Alembic 表与方案 v1 制品记录。完整隔离 API 回归：`59 passed, 5 skipped`。
- 部署验收：运行中 PostgreSQL 已有 `alembic_version`、`artifact_versions` 与 LangGraph 的 `checkpoints`/`checkpoint_blobs`/`checkpoint_writes`。以独立 Graph probe 实测“interrupt → 强制重建 API 容器 → Command(resume)”成功返回原始状态和审阅决策。
- 新增 `../architecture/CURRENT_PROJECT_DIRECTORY.md`，记录当前实际代码目录、职责、运行时边界与关键安全约束。

## 2026-08-19：项目结构收口与清理

- `../architecture/PROJECT_STRUCTURE.md` 已从目标态目录草图改为当前实际目录、运行架构、技术栈和安全边界；不再列出不存在的 `packages/`、`orchestrator/` 或虚构的路由拆分。
- 删除过期交接文档、Windows `Zone.Identifier` 元数据、未被 Compose 引用的 Worker runtime Dockerfile，以及可再生成的本地 `.venv`、Python 缓存、前端 `node_modules/dist`。
- `.dockerignore` 不再反向纳入前端 `dist`，前端构建完全在 Docker Node 阶段完成；Docker 内 Vue 生产构建通过，Web 容器已重建并返回 HTTP 200。

## 2026-08-20：专业 Agent 审阅工作台

- 完成 Vue 侧“研究审阅 Dock”：概览、11 阶段流程、制品版本、RAG 证据与脱敏事件追踪成为同一右侧可折叠审阅面板；普通问答默认不被完整面板挤占。
- 新增完整研究工作流发起表单，可选择研究问题、已有数据集和至多 12 份项目私有知识资源，真实调用既有 Parent Research Workflow API；完成后从会话状态、工作流与 SSE timeline 恢复界面。
- HITL 事件会自动唤起研究者审阅窗口，支持 approve/revise/cancel 的跨进程工作流恢复；页面明确声明这只恢复编排，不会直接启动医学统计执行。
- 新增 `researchReview` Pinia Store：实现事件去重、序列保护、最高制品版本、会话水合和无正文的安全 UI 投影；`response.delta`、患者级数据、原始文献块和链式推理不进入该 Store。
- 从 Iconsax 官方 Free npm 包在项目内部 Docker Node 环境中机械筛选 36 个实际使用图标，作为项目内静态子集交由 `AppIcon.vue` 统一渲染；无运行时第三方请求、无 Pro 图标和无 API Key。许可记录见 `../assets/THIRD_PARTY_ASSETS.md`。
- 视觉验收：在真实 `http://127.0.0.1:5173` 上验证助手三栏布局、审阅抽屉、工作流发起表单、知识库与上传入口；1440px、768px、375px 均无横向溢出，移动端启动表单保持在可视范围内。Vue Docker 内单测与生产构建均通过，Web 容器已重建。

## 2026-08-20：多格式数据盘点

- 数据上传从仅 JSON 内嵌 CSV 升级为真实 multipart 文件上传，前端可选择 CSV、TSV、TXT、DAT、XLSX、JSON、JSONL。
- API 在项目私有卷保存原始文件，再确定性规范化为 UTF-8 `analysis.csv`；DatasetProfile 继续只保存样本量、变量数和缺失汇总，不保留行值。Worker 始终只读取规范化路径，既有统计执行链路无需为格式分叉。
- `.dat` / `.txt` 必须通过一致字段数与可靠分隔符检测；不明确、单列或字段数不一致时返回可理解的 422，不会静默猜测字段。XLSX 读取首个非空工作表；JSON/JSONL 仅接受对象记录集合。
- 容器 API 新增 XLSX、DAT 和歧义 DAT 回归；隔离全量 API 为 `75 passed, 5 skipped`。Vue 单测及生产构建通过，API/Web 镜像均已重建。

## 2026-08-20：研究数据格式注册表扩展

- 数据盘点从少量文本格式升级为容器内格式注册表：支持 CSV/TSV/TAB/TXT/DAT/PSV、JSON/JSONL/NDJSON、XLSX/XLS/XLSM/XLSB/ODS、Parquet/PQ/Feather/Arrow/IPC/ORC、SPSS SAV/ZSAV/POR、Stata DTA、SAS SAS7BDAT/S7BDAT/XPT、R RDS/RDA/RDATA、ARFF、SQLite、HTML/XML、Avro，以及受上限保护的 CSV/JSON GZIP。
- 所有来源都在 API 容器的只读解析器中转换为 UTF-8 `analysis.csv`；原始私有文件保留用于审计，Redis Worker 与医学统计 skill 保持只读取这一标准输入。新增格式不会让患者行、工作簿宏、数据库 SQL 或 Python/R 序列化对象进入 Agent。
- 多工作表 Excel、多对象 RData、多表 SQLite、多 HTML 表不会默认选取首个表；API 返回候选名称，前端提供“工作表 / 数据表名称”重试入口。文件仍受 50MB 上传、250MB 解压/规范化、200 万行和 2,000 列保护。
- TDD：先以 `69a74ae` 提交格式注册与 Stata/Parquet RED 覆盖；后续容器回归验证 SPSS、SAS XPT、RDS、Feather、Arrow、ORC、Avro、SQLite、ARFF、HTML/XML、GZIP 和多表显式选择，`9 passed`。
## 2026-08-21：研究审阅—结果—下载闭环

- 挂载全局 `ResearchReviewDock`；审阅、timeline、HITL、RAG 证据和 `ArtifactVersion` 不再局限于聊天页。
- 新增正式 `researcher-review-packet/v1`：审阅包只含数据汇总、方法 Contract、风险/限制和哈希。研究者必须确认数据范围、方法、风险三项，旧 `/api/plans/{plan_id}/confirm` 固定返回 `410 Gone`。
- API 排队前和 Redis Worker 实际调用 R/Skill 前均复核 `researcher-review/v1`、当前方案哈希、审阅包哈希、确认项和审阅人；缺一项即安全失败，不执行统计。
- 新增 `result_exports` Alembic `20260821_07`、`result_delivery.py`、单制品安全下载与项目私有 ZIP 导出。ZIP 自动生成 `EXPORT_MANIFEST.json`、SHA-256、方案哈希和排除清单；患者级/源数据与模型二进制不进入下载列表或 ZIP。
- Vue 新增“结果与交付”工作台及 `ResearcherReviewDialog`，接入已验证 ResultBundle、受控结果解释、允许制品、Artifact Version 与 ZIP 下载。历史完成运行可以查看/下载，不能凭旧确认重新执行。
- 隔离回归：API `92 passed, 5 skipped`；Vue `8 passed` 且生产构建通过。Compose API/Web/Worker 已重建；数据库已迁移至 `20260821_07`。

## 2026-08-22：统计图中文化与论文式结果报告

- 修复症状网络等 R 图的中文乱码根因：完整 Worker 与 runtime overlay 均在 Docker 内安装并缓存 `fonts-noto-cjk`；共享 R 图形工具优先解析 `Noto Sans CJK SC`，并在网络节点、标签和标题写图前显式 UTF-8 规范化。旧运行已生成的 PNG 不会被原地修改，重新执行相应运行即可生成中文正确的新制品。
- Word 最终报告的所有正文字段、标题、表格、页眉页脚和样式在保存前统一强制为纯黑文本；图表保留其统计编码色彩，不把结果图误改成单色。前端的论文式报告预览采用白纸黑字的打印阅读样式，不再以主题强调色污染正文。
- 新增 `Scientific Writing Agent` 的 `academic_llm` 写作模式：它经 `scientific_writing -> GRADE_MODEL` 路由请求 OpenAI 兼容 JSON，只接收 EvidenceMap、已确认方案和结果解释中的引用性声明。每个实质句必须带已存在的 `[claim-id]`；新增数值、方法、文献事实或因果措辞会被质量门拒绝，并自动回退到详细的确定性证据报告。写作专用路由默认给出 45 秒预算和 1,400 token 上限，且 prompt v3 将四段式输出限制在 1,200 个中文字符内，避免长报告无界阻塞。DeepSeek V4 的写作请求显式关闭 thinking，防止 reasoning 耗尽 JSON 输出预算；主 Agent/RAG 的推理配置不受影响。
- 结果与交付页新增“论文式结果报告”卡片，可选择模型学术润色或确定性证据报告，展示模型/回退状态，并从项目隔离的安全端点下载 Markdown。前端查询已存在解释制品后才创建，避免页面重复操作产生冗余解释版本。
- 验证：API 专项 `7 passed`，统计交付专项 `9 passed`，隔离 API 全量 `108 passed, 5 skipped`。运行中 API 对已配置的 `deepseek-v4-pro` 做最小 JSON 连通性探测成功；遥测只记录模型/时延/状态，不记录提示词、患者数据或模型正文。

## 2026-08-22：网络结果证据化复测

- 发现首轮网络分析论文式草稿只得到通用结果字段，未把已验证的中心性汇总表纳入 `AnalysisResultBundle`；这会使模型诚实地提示“缺少结构性结果”，但无法形成可用的网络结果段落。
- 已在通用 ResultBundle 适配层加入 `NetworkCentralityFinding`：仅接受声明为网络模块结果的中心性表，规范化节点、强度、可选桥接强度和诊断。EvidenceMap 现在将 Top-3 中心性、桥接中心性（如有）、样本量/节点比和 Bootstrap 成功率转为带定位的声明；不读取或持久化原始行、相关矩阵或正文块。
- 已以历史确认方案重新执行三个独立数据维度（发生频率、严重程度、困扰程度）的症状网络分析，并重新生成学术报告、Word 报告、中文网络图、中心性/Bootstrap 表、审计制品和安全 ZIP。输出是新目录，不覆盖旧验收结果。
- 运行 Worker 已改用显式 `medstatforge-worker-base` runtime overlay，避免 overlay 自引用 `latest`；完整镜像仍可从 `Dockerfile.r` 独立重建。运行时已确认 Noto CJK 字体和新结果适配器可用。
- 验证：隔离 API 全量回归 `112 passed, 5 skipped`；网络结果/学术写作专项 `9 passed`；Worker 中文图与单色报告专项 `3 passed`；Web 同源入口健康。
