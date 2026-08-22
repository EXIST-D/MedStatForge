# MedStatForge 当前项目目录

> 更新：2026-08-22。此清单描述当前实际实现，不包含 `.git`、`node_modules`、`__pycache__`、构建产物或 Docker named volumes。

```text
MedStatForge/
├─ apps/
│  └─ web/                         # Vue 3 + Vite + Pinia 研究工作台
│     ├─ src/components/            # Chat、知识库、Trace、Sidebar 等可维护组件
│     ├─ src/components/data/        # 原子数据集、DataBundle 安全审计、组合方案工作区
│     ├─ src/components/knowledge/   # 资源状态、方法字段/断言证据、索引版本与重建面板
│     ├─ src/components/plans/      # ModulePlanEditor、ResearcherReviewDialog 与动态表单
│     ├─ src/components/results/    # ResultBundle、解释、论文式写作、允许制品与 ZIP 交付 UI
│     ├─ src/stores/                # workspace / chat / knowledge 状态
│     ├─ src/types/                 # API 与界面共享类型
│     ├─ src/utils/                 # Markdown、显示辅助函数
│     └─ nginx.conf                 # 生产静态站与同源 /api 反向代理
├─ docs/
│  ├─ README.md                       # 文档导航、分类约定和维护规则
│  ├─ product/MVP_SPEC.md             # 历史首版范围、验收与非目标
│  ├─ architecture/                   # 当前/目标目录、状态治理、差距审查
│  ├─ agent/                          # 多 Agent 总体方案、审阅、评测、方法复现
│  ├─ features/                       # 数据导入与动态统计方案功能契约
│  ├─ development/                    # 维护基线、计划归档、发现与按日期进度日志
│  └─ assets/                         # 第三方前端资产记录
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
│  │  │  ├─ result_delivery.py      # 允许制品、manifest ZIP、受控下载解析
│  │  │  ├─ state_service.py        # reference-only ProjectState/SessionState 与快照
│  │  │  ├─ trace_events.py         # sse-event/v1 信封、脱敏 timeline 事件
│  │  │  ├─ agent_evaluations.py    # 合成黄金 fixture、专业指标和评测报告
│  │  │  ├─ prompts.py              # code-owned prompt key/version/SHA-256
│  │  │  ├─ prompt_registry.py      # prompt_definitions 不可变登记
│  │  │  ├─ model_router.py         # role route、fallback、无敏感模型调用遥测
│  │  │  ├─ research_workflow.py    # Parent LangGraph、PostgresSaver、interrupt/resume
│  │  │  ├─ agent_runtime.py        # 会话型主 Agent、受限 Tool、SSE
│  │  │  ├─ method_reproduction.py  # MethodProfile Reduce、skill 模块匹配与变量映射
│  │  │  ├─ data_bundles.py         # 多数据集关系、聚合连接审计、确认哈希
│  │  │  ├─ method_extraction.py    # 解析版本/MethodRegion 优先的字段提取与缓存
│  │  │  ├─ evidence_assertions.py  # 字段级支持/反证/不足结论，不复制原文
│  │  │  ├─ rag_cache.py            # 索引签名隔离的项目范围检索缓存
│  │  │  ├─ rag_evaluations.py      # 无用户数据的 RAG 金标指标与部署回归
│  │  │  ├─ specialist_agents/      # 方法、数据、统计规划、结果、科研写作 Agent
│  │  │  ├─ contracts/              # Pydantic Contract 与旧 MVP 适配器
│  │  │  ├─ rag_orchestrator.py     # RAG 图：改写、并行检索、证据评分、HITL
│  │  │  ├─ document_parser.py      # PDF/DOCX/XLSX/HTML 解析、清洗、三级分块
│  │  │  ├─ milvus_store.py         # Dense + BM25 + Hybrid/RRF 存取
│  │  │  ├─ worker.py               # Redis Worker 入口与结果导入
│  │  │  └─ scientific_outputs.py   # 结果解释、EvidenceMap、网络中心性声明、写作质量门与安全 Markdown 导出
│  │  ├─ migrations/                # 不可变 Alembic 应用迁移
│  │  │  └─ versions/               # 01–14：含数据包、解析/OCR、组合、断言与索引版本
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
├─ compose.yaml                     # Web、API、Worker、Postgres、Redis、Milvus、Embedding、OCR
└─ README.md                        # 唯一根目录说明、启动和文档入口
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
- Worker 默认使用完整 `Dockerfile.r`；开发期可以显式设置 `MEDSTATFORGE_WORKER_DOCKERFILE=services/worker/Dockerfile.runtime`，它只继承已验证的内部 Worker 镜像，绝不使用 WSL 的 Python、R 或医学 skill。两个镜像均内置 Noto CJK 字体，统计网络图在容器中以 UTF-8 中文标签重新生成。
- `analysis_plan` 仍需独立的人工 confirm 和哈希锁定，`workflow resume` 绝不等同于统计执行授权。正式确认必须绑定 `researcher-review/v1` 审阅包及数据/方法/风险三项勾选，API 与 Worker 都会复核。
- `result_exports` 只登记由结果交付 allow-list 生成的 ZIP；`EXPORT_MANIFEST.json` 记录校验和、方案哈希和排除项。浏览器只能以不透明 ID 下载制品，不能提交服务器文件路径。
- `DataBundle` 是多个不可变 Dataset 的显式关系与安全聚合审计；它不产生隐式拼表。`CompositeAnalysisPlan` 只可引用已确认且哈希仍匹配的子方案，Worker 对子运行失败返回 `partial` 而不是伪造完成。
- 知识资源保留解析版本、页级质量与 MethodRegion。方法字段和 EvidenceAssertion 仅保存页/章节/chunk 引用；来源片段仅在研究者按需打开时读取。项目索引以候选版本验证后原子激活，失败候选不会参与检索。
- 论文式结果报告由 `Scientific Writing Agent` 使用 `GRADE_MODEL` 的 `scientific_writing` 路由生成；模型只接收 EvidenceMap、已确认方案和已验证结果的引用性声明，所有实质句须带 `[claim-id]`。未配置、超时或未通过质量门时，系统保留同样可审阅的确定性证据报告，绝不把患者行交给模型。
