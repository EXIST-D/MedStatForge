# 项目代码框架与技术栈说明

> 本文同时保留目标结构和当前实现映射。首版将 API、编排和 RAG 同部署于 Docker API 容器，代码仍按模块边界拆分；统计执行固定在独立 Worker 容器。

## 1. 顶层仓库结构

```text
MedStatForge/
├─ apps/
│  └─ web/                         # 浏览器前端：项目、知识库、研究助手、方案和结果
├─ services/
│  ├─ api/                         # FastAPI HTTP API；不执行长耗时任务
│  ├─ orchestrator/                # 主 Agent、LangGraph 工作流和 Tool 路由
│  └─ worker/                      # 异步任务：入库、方法总结、统计运行、报告验证
├─ packages/
│  ├─ contracts/                   # 前后端共享的 OpenAPI/Pydantic/JSON Schema 契约
│  ├─ rag-core/                    # 文档解析、分块、检索、重排和引用对象
│  └─ analysis-adapter/            # 医学 skill 适配器，不复制统计实现
├─ integrations/
│  └─ medical-analysis-skill/      # 对外部 skill 的版本、路径和运行约束说明
├─ db/
│  ├─ migrations/                  # Alembic 数据库迁移
│  └─ seed/                        # 本地开发用的最小初始化数据
├─ infra/
│  ├─ docker/                      # Dockerfile、R 运行镜像、模型/字体依赖
│  ├─ compose/                     # 本地 Compose 与后续生产 Compose 变体
│  └─ scripts/                     # 启停、健康检查、备份、恢复脚本
├─ tests/
│  ├─ contract/                    # API、事件和 Agent/Tool 契约测试
│  ├─ integration/                 # PostgreSQL、Redis、Milvus、Worker 联调
│  └─ e2e/                         # 浏览器端完整研究流程
├─ docs/
│  ├─ architecture/                # 架构决策记录与数据流
│  ├─ api/                         # API 与 SSE 文档
│  └─ operations/                  # WSL2、Docker、备份、升级和故障恢复
├─ data/                           # 本地开发挂载点；正式数据使用 Docker volume
├─ .env.example                    # 环境变量模板，禁止放真实密钥
├─ compose.yaml                    # 默认 WSL2 + Docker Compose 入口
├─ pyproject.toml                  # Python workspace、lint、pytest
├─ package.json                    # 前端/根级脚本
└─ README.md                       # 启动方式、产品概览和开发入口
```

## 2. 前端 `apps/web`

```text
apps/web/src/
├─ app/                 # 路由、全局布局、错误边界、权限守卫
├─ pages/
│  ├─ ProjectHome/      # 项目概览
│  ├─ KnowledgeBase/    # 文献、代码、量表、字典上传及检索
│  ├─ DataCenter/       # 数据上传、盘点和质量报告
│  ├─ ResearchAssistant/ # 主研究助手对话与 RAG Trace
│  ├─ AnalysisPlan/     # 完整方案表单、证据映射和确认
│  └─ AnalysisRuns/     # 运行状态、结果产物和审计信息
├─ components/
│  ├─ knowledge/        # 资源卡片、来源定位、方法卡
│  ├─ plan/             # 方案字段、变量映射、确认门
│  ├─ rag/              # 检索来源、分数、重写与证据轨迹
│  └─ results/          # 表格、图片、诊断和文件下载
├─ stores/              # Pinia：project、knowledge、chat、plan、runs
├─ api/                 # 仅封装 HTTP/SSE，不放业务决策
├─ schemas/             # 前端表单类型，与 packages/contracts 对齐
└─ styles/              # 主题、医学表格和可访问性样式
```

技术栈：Vue 3、TypeScript、Vite、Vue Router、Pinia、Element Plus（表单/表格/上传）、`markdown-it`（受控 Markdown）、原生 `fetch` + `ReadableStream`（SSE）。统计图形优先展示 R 生成的 SVG/PNG，不在前端重新计算统计量。

## 3. API 服务 `services/api`

```text
services/api/app/
├─ main.py               # FastAPI 入口、CORS、异常处理、健康检查
├─ api/
│  ├─ routes/
│  │  ├─ projects.py     # 项目边界
│  │  ├─ resources.py    # 知识资源上传/版本/删除
│  │  ├─ datasets.py     # 数据集与盘点任务
│  │  ├─ chat.py         # 主研究助手与流式事件
│  │  ├─ plans.py        # 方案草案、审阅、确认、版本
│  │  ├─ runs.py         # 执行、状态、产物
│  │  └─ health.py       # 服务和依赖健康状态
│  ├─ dependencies.py    # project、user、db session 等依赖
│  └─ errors.py          # 统一错误码
├─ domain/               # 业务实体和状态转换，不依赖 FastAPI
│  ├─ projects/
│  ├─ knowledge/
│  ├─ analysis_plans/
│  └─ runs/
├─ repositories/         # SQLAlchemy/Milvus/文件存储访问
├─ schemas/              # Pydantic 请求/响应模型
├─ auth/                 # 首版本地单用户 token；预留 RBAC 接口
└─ settings.py           # Pydantic Settings，所有配置从环境读取
```

技术栈：Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2、Alembic、`httpx`、`python-multipart`。API 只负责鉴权、校验、创建任务、读取状态和返回文件，禁止在请求线程中执行 R、embedding 或大型解析。

### 当前 Agent 迁移映射（Phase 3/5）

当前仓库仍采用单 API 容器部署，但已建立后续 `services/orchestrator` 的代码边界：

```text
services/api/app/
├─ contracts/                 # Phase 1：Pydantic 研究 Contract 与兼容适配器
├─ specialist_agents/         # Phase 2：Methodology/Data Explorer/Planning
│  ├─ base.py                 # AgentTask、WorkingState、模型回退与 AgentResult
│  ├─ methodology.py          # MethodProfile Specialist
│  ├─ data_explorer.py        # DatasetProfile Specialist
│  ├─ planning.py             # AnalysisPlanDraft Specialist
│  ├─ result_interpretation.py # Phase 5：只读验证后结果包，输出解释与推断边界
│  ├─ scientific_writing.py   # Phase 5：只从 EvidenceMap 生成可审阅草稿
│  └─ registry.py             # bounded Specialist 注册与调度
├─ request_router.py          # Phase 3：规则 + typed RequestRoute，不开放 Tool 权限
├─ research_workflow.py       # Phase 3：Parent LangGraph 的路由、并行 join、规划与校验
├─ plan_validation.py         # Phase 4：deterministic validator、ApprovalPayload 与 plan hash
├─ scientific_outputs.py      # Phase 5：结果包、Result QA、EvidenceMap、Manuscript QA
├─ agent_evaluations.py       # Phase 6：版本化安全/路由/Contract 回归评测
├─ workflow_replay.py         # Phase 6：不执行模型的工作流 Contract 回放校验
├─ agent_runtime.py           # 当前主 Agent；通过 delegation Tool 调度 Specialist
├─ database.py                # Project、Plan、Run、Workflow、结果解读、EvidenceMap、草稿记录
└─ rag_orchestrator.py        # 共享 LangGraph RAG 基础设施，不改造成常驻 Agent
```

复杂研究请求已通过 Parent LangGraph 运行；简单聊天仍复用主 Agent。当前 API 与编排仍同容器部署，后续只在需要独立扩缩容时再迁移为独立 orchestrator 服务。

### 已实现的结果与写作产物链路

```text
Redis Worker 导入的 analysis_results.json
  -> 已完成运行 + 项目归属 + 数据集归属 + plan hash 安全门
  -> AnalysisResultBundle
  -> Result Interpretation Agent + Result QA
  -> 持久化 ResultInterpretation
  -> EvidenceMap + EvidenceMap QA
  -> Scientific Writing Agent + Manuscript QA
  -> 持久化 ScientificDraft（等待研究者审阅）
```

这里的所有箭头传递 Pydantic Contract 或其持久化 JSON，不传递原始数据行；写作端只能使用 EvidenceMap 中可定位到运行、方案、表格或文献的声明。

### Phase 6 评测与可观测性

```text
Session / SSE / Parent Workflow
  -> AgentTraceRecord（不含 token、正文、原始行或文献摘录）
  -> 项目级 Trace API

ResearchWorkflowRecord
  -> deterministic validation replay
  -> WorkflowReplayRecord（状态 SHA-256、Contract、观察到的工具）

Agent regression catalog
  -> permission / routing / contract / grounding checks
  -> EvaluationRunRecord
```

技术栈保持为 FastAPI、Pydantic、SQLAlchemy 与 PostgreSQL；评测基线不调用模型，因此可在离线 Docker 回归中稳定运行。后续模型质量评测将使用单独 fixture 与显式开关，不能混入生产会话。

## 4. 主 Agent 与编排 `services/orchestrator`

```text
services/orchestrator/app/
├─ graph.py               # 主 LangGraph：理解 → 路由 → Tool → 方案/回答
├─ state.py               # ResearchState、EvidenceState、PlanState
├─ policies.py            # Tool 白名单、预算、确认门和数据隐私策略
├─ agents/
│  ├─ research_assistant.py # 主 Agent
│  ├─ evidence_agent.py     # 证据检索与冲突标记
│  ├─ method_agent.py       # MethodProfile 生成/更新
│  ├─ data_agent.py         # 调用数据盘点，不直接读取患者值给模型
│  ├─ planning_agent.py     # 生成 AnalysisPlan 草案
│  └─ result_agent.py       # 解释已验证结果
├─ tools/
│  ├─ knowledge_search.py
│  ├─ method_summary.py
│  ├─ inspect_dataset.py
│  ├─ draft_plan.py
│  └─ read_verified_results.py
├─ prompts/                # 系统提示和结构化输出提示，版本化
├─ model_gateway.py         # OpenAI-compatible API、模型角色和超时重试
└─ events.py                # SSE 事件：planning/retrieving/grading/waiting/complete
```

技术栈：LangGraph、LangChain Core、Pydantic structured output、OpenAI-compatible `langchain-openai`；模型网关通过环境变量切换模型。主 Agent 不拥有执行 R 的 Tool；执行请求必须由 API 在方案确认后创建 `AnalysisRun`。

## 5. RAG 核心 `packages/rag-core`

```text
rag_core/
├─ loaders/                # PDF、DOCX、XLSX、HTML、Markdown、R/Python、纯文本
├─ parsers/                # 章节、表格、图注、代码结构和量表结构解析
├─ normalizers/            # Unicode、编码、页码、标题、文档类型规范化
├─ chunking/
│  ├─ hierarchical.py      # Parent/L1-L2-L3 层级块
│  ├─ section_aware.py     # Methods/Results/量表章节感知切块
│  └─ code_aware.py        # 函数/类/注释切块
├─ metadata.py             # ResourceProfile、MethodProfile、ChunkMetadata
├─ embeddings.py           # Dense embedding 与模型版本
├─ sparse.py               # Milvus BM25 服务端函数
├─ retrievers/             # dense、sparse、hybrid、metadata filter
├─ rerank.py               # 可插拔 reranker
├─ citations.py            # 页码、章节、块级引用对象
├─ ingestion.py            # 入库任务编排
└─ evaluation/             # 后续 gold chunk、召回率、RRF/rerank 评估
```

技术栈：`pypdf`/PyMuPDF、`python-docx`、`openpyxl`、`unstructured`、LangChain text splitters、`sentence-transformers`、Milvus 2.5+（Dense + BM25）、可选 Jina Rerank。所有索引记录必须带 `project_id`、`resource_version_id` 和模型版本。

## 6. Worker 与任务系统 `services/worker`

```text
services/worker/app/
├─ queue.py                 # 任务注册、重试、幂等键
├─ jobs/
│  ├─ ingest_resource.py    # 解析、切块、embedding、入库
│  ├─ summarize_methods.py  # 生成 MethodProfile
│  ├─ inspect_dataset.py    # 调用医学 skill inspect
│  ├─ execute_analysis.py   # 只接受 confirmed plan
│  └─ validate_report.py    # 结果和报告验证
├─ runners/
│  ├─ skill_runner.py       # 子进程/容器调用适配器
│  └─ process_policy.py     # 超时、资源限制、路径白名单
└─ progress.py              # 持久化进度与 SSE 事件
```

技术栈：Celery + Redis（任务队列与重试）、Python subprocess/Docker SDK、固定 R 4.3+ 运行镜像。Worker 使用项目级运行目录；原始数据挂载只读，输出目录单独挂载。执行阶段不允许任意 shell 命令和运行时自动装包。

## 7. 医学统计适配器 `packages/analysis-adapter`

```text
analysis_adapter/
├─ config_builder.py        # 表单 AnalysisPlan → analysis_config.yml
├─ preflight.py             # schema、确认状态、指纹和路径校验
├─ skill_locator.py         # 定位挂载的 skill 版本
├─ runner.py                # 调用 run_pipeline.py
├─ result_reader.py         # 读取 analysis_results.json/rds 索引
├─ artifact_mapper.py       # 表、图、报告和审计文件映射
└─ contracts.py             # 运行输入/输出契约
```

医学 skill 作为独立版本化依赖挂载或打包，首版不复制其内部模块。适配器只负责协议转换、安全校验和生命周期管理；统计计算仍由 skill 自己完成。

## 8. 数据与基础设施

| 部分 | MVP 技术栈 | 主要用途 |
|---|---|---|
| 元数据 | PostgreSQL 16 + SQLAlchemy + Alembic | 项目、资源、方案、运行、审计 |
| 向量检索 | Milvus 2.5+ | Dense 向量、BM25、混合检索 |
| 缓存/队列 | Redis 7 + Celery | 任务、进度、热点会话与临时状态 |
| 文件存储 | Docker named volume | 原始资源、运行目录和产物 |
| embedding | sentence-transformers，可配置远程 embedding | 中文/英文医学文本向量化 |
| LLM | OpenAI-compatible API | 主 Agent、证据评分、方法总结 |
| 统计 | R 4.3+ + 现有 medical skill | 分析、图形、报告与诊断 |
| 前端构建 | Node 20 + Vite | Web 开发和生产构建 |
| 反向代理 | Nginx（可选） | 前后端分离部署和静态资源 |
| 日志 | Python 标准 logging + JSON formatter | 调试、审计、运行追踪 |

## 9. Docker Compose 服务

```text
web          # Vue 构建产物或 Vite 开发服务器
api          # FastAPI
orchestrator # 主 Agent/RAG 编排，可与 api 合并但建议逻辑隔离
worker       # Celery Worker + R/Python 执行能力
postgres     # 业务元数据
redis        # 队列/缓存
etcd         # Milvus 依赖
minio        # Milvus 依赖
milvus       # 向量数据库
```

首版可以将 `api` 与 `orchestrator` 部署在同一容器、代码上保持模块边界；`worker` 必须单独容器。这样先降低本地启动复杂度，同时不牺牲后续拆分空间。

## 10. 测试框架

- Python 单元/契约：pytest、pytest-asyncio、Pydantic schema tests。
- RAG 联调：Docker 依赖服务、固定小型知识库、gold chunk 与引用完整性测试。
- R 统计：沿用 skill 自带测试与输出契约验证。
- 前端：Vitest、Vue Test Utils。
- 端到端：Playwright，覆盖“上传资源 → 生成方案 → 确认 → 运行 → 下载报告”。
- 安全测试：项目隔离、路径穿越、文件类型、Prompt 注入、未确认执行拒绝。

## 11. 代码与注释约定

- API 路由只做协议层工作，业务逻辑放 domain/service；
- Agent 只通过 Tool 接口访问业务能力；Tool 不直接操作前端状态；
- 所有长任务实现幂等键、状态持久化和可重试；
- 关键状态转换、方案确认门、数据只读边界和文件路径校验必须写中文注释；
- 统计结果不得在 Python/前端重新计算；
- 每个新模块必须同步添加 schema、测试和 README 注释；
- 注释解释“为什么有此约束”，不要重复代码表面含义。

## 12. 推荐实现顺序

1. Compose 基础环境、项目模型、资源上传和任务状态；
2. 知识库解析、分块、Milvus 混合检索和引用展示；
3. MethodProfile 与统计方法总结 Tool；
4. 数据盘点 Tool 和方案领域模型；
5. 主 Agent 三类入口及表单化方案审阅；
6. medical skill 适配器与独立 Worker；
7. 结果展示、报告下载、审计与 E2E 测试；
8. 再根据 MVP 使用反馈扩展多用户和云端部署。
