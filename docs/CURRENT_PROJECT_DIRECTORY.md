# MedStatForge 当前项目目录

> 更新：2026-08-21。此清单描述当前实际实现，不包含 `.git`、`node_modules`、`__pycache__`、构建产物或 Docker named volumes。

```text
MedStatForge/
├─ apps/
│  └─ web/                         # Vue 3 + Vite + Pinia 研究工作台
│     ├─ src/components/            # Chat、知识库、Trace、Sidebar 等可维护组件
│     ├─ src/components/plans/      # ModulePlanEditor、ModuleField 与动态表单状态
│     ├─ src/stores/                # workspace / chat / knowledge 状态
│     ├─ src/types/                 # API 与界面共享类型
│     ├─ src/utils/                 # Markdown、显示辅助函数
│     └─ nginx.conf                 # 生产静态站与同源 /api 反向代理
├─ docs/
│  ├─ 医学科研 AI Agent 完整架构与实施方案.md  # 产品与多 Agent 目标架构
│  ├─ DYNAMIC_STATISTICAL_PLAN_FORMS.md         # Skill 驱动统计方案表单契约与安全边界
│  ├─ ARCHITECTURE_GAP_ANALYSIS.md            # 方案与当前实现的差距、阶段状态
│  ├─ STATEFUL_AGENT_FOUNDATION.md             # 状态、版本、SSE、Prompt、模型路由契约
│  ├─ METHOD_SYNTHESIS_AND_REPRODUCTION.md     # 多文献 Map-Reduce 与保守复现映射
│  ├─ GOLDEN_EVALUATION_AND_SSE_REGRESSION.md  # 黄金指标、SSE 生命周期和 E2E 契约
│  └─ CURRENT_PROJECT_DIRECTORY.md             # 本文件：实际项目框架索引
├─ integrations/
│  └─ medical-analysis-skill/      # 随 Worker 镜像发布的医学统计 skill 快照
├─ services/
│  ├─ api/
│  │  ├─ app/
│  │  │  ├─ main.py                 # FastAPI 路由、项目隔离、持久化边界
│  │  │  ├─ analysis_module_catalog.py # registry -> 专用表单 schema、安全配置生成
│  │  │  ├─ database.py             # SQLAlchemy 领域表；不再 create_all
│  │  │  ├─ db_migrations.py        # API 启动时调用 Alembic upgrade
│  │  │  ├─ artifact_versions.py    # append-only 制品版本哈希与父版本链
│  │  │  ├─ state_service.py        # reference-only ProjectState/SessionState 与快照
│  │  │  ├─ trace_events.py         # sse-event/v1 信封、脱敏 timeline 事件
│  │  │  ├─ agent_evaluations.py    # 合成黄金 fixture、专业指标和评测报告
│  │  │  ├─ prompts.py              # code-owned prompt key/version/SHA-256
│  │  │  ├─ prompt_registry.py      # prompt_definitions 不可变登记
│  │  │  ├─ model_router.py         # role route、fallback、无敏感模型调用遥测
│  │  │  ├─ research_workflow.py    # Parent LangGraph、PostgresSaver、interrupt/resume
│  │  │  ├─ agent_runtime.py        # 会话型主 Agent、受限 Tool、SSE
│  │  │  ├─ method_reproduction.py  # MethodProfile Reduce、skill 模块匹配与变量映射
│  │  │  ├─ specialist_agents/      # 方法、数据、统计规划、结果、科研写作 Agent
│  │  │  ├─ contracts/              # Pydantic Contract 与旧 MVP 适配器
│  │  │  ├─ rag_orchestrator.py     # RAG 图：改写、并行检索、证据评分、HITL
│  │  │  ├─ document_parser.py      # PDF/DOCX/XLSX/HTML 解析、清洗、三级分块
│  │  │  ├─ milvus_store.py         # Dense + BM25 + Hybrid/RRF 存取
│  │  │  ├─ worker.py               # Redis Worker 入口与结果导入
│  │  │  └─ scientific_outputs.py   # 结果解释、EvidenceMap、写作质量门
│  │  ├─ migrations/                # 不可变 Alembic 应用迁移
│  │  │  └─ versions/               # 01 legacy、02 version、03 state、04 synthesis/reproduction
│  │  ├─ tests/                     # API、RAG、Agent、Contract、持久恢复回归
│  │  ├─ alembic.ini                # Alembic 配置
│  │  ├─ requirements.txt           # API 容器唯一 Python 依赖清单
│  │  ├─ Dockerfile                 # 完整隔离 API 镜像
│  │  └─ Dockerfile.runtime         # 基于内部镜像的快速代码覆盖镜像
│  ├─ embedding/                    # 独立 BAAI/bge-m3 HTTP embedding 服务
│  └─ worker/                       # Python/R 4.4 医学统计执行镜像
│     ├─ Dockerfile.r                # 完整、可从零构建的隔离 R Runtime
│     └─ Dockerfile.runtime          # 仅覆盖项目代码/小型依赖的内部镜像 overlay
├─ scripts/
│  └─ bootstrap-internal-images.sh  # 构建可复用的内部基础镜像
├─ compose.yaml                     # Web、API、Worker、Postgres、Redis、Milvus、Embedding
├─ PROJECT_STRUCTURE.md             # 初始设计与技术栈说明
├─ MVP_SPEC.md                      # MVP 范围、验收与非目标
├─ task_plan.md                     # 项目持续任务规划
├─ findings.md                      # 探索与设计决策记录
└─ progress.md                      # 按日期的开发进度日志
```

## 运行时边界

```text
Vue Web -> FastAPI -> PostgreSQL / Milvus / Redis
                    -> LangGraph Parent Workflow -> Specialist Contracts
                    -> confirmed plan only -> Redis Worker -> R medical skill
```

- PostgreSQL：业务元数据、ProjectState/SessionState、会话、工作流、制品版本、SSE timeline、prompt/model 审计；应用结构只由 Alembic 管理。
- LangGraph PostgreSQL checkpointer：库自身的 checkpoint 表，用于跨 API 进程恢复 HITL；它只保存引用和契约状态。
- Docker named volumes：私有原文件、数据集、运行输出和模型缓存；均不由 LLM 直接读取患者行。
- Worker 默认使用完整 `Dockerfile.r`；开发期可以显式设置 `MEDSTATFORGE_WORKER_DOCKERFILE=services/worker/Dockerfile.runtime`，它只继承已验证的内部 Worker 镜像，绝不使用 WSL 的 Python、R 或医学 skill。
- `analysis_plan` 仍需独立的人工 confirm 和哈希锁定，`workflow resume` 绝不等同于统计执行授权。
