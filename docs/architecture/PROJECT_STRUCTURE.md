# MedStatForge 项目结构与技术栈

> 更新：2026-08-21。本文只描述仓库中实际存在且已接入运行时的模块；未来拆分设想不再伪装成当前目录。

## 运行架构

```text
Vue 3 Workbench (Nginx)
  -> FastAPI API
     -> PostgreSQL: 业务元数据、ProjectState / SessionState、工作流、制品版本、SSE 事件、模型审计
     -> Milvus: Dense + BM25 hybrid retrieval
     -> Redis: 统计任务队列
     -> BGE-M3 embedding service
     -> LangGraph: RAG 图、Research Workflow、HITL checkpoint
  -> Redis Worker -> R 4.4 -> medical-analysis-skill
```

所有服务在 Docker Compose 私有网络中运行。浏览器只访问 `web` 的 `http://127.0.0.1:5173`；原始资源、数据集和分析产物存入 Docker named volume，不依赖宿主机 Python、R 或 skill。

## 实际目录

```text
MedStatForge/
├─ apps/web/                         # Vue 3 + TypeScript + Vite + Pinia
│  ├─ src/components/chat/            # SSE 对话、Markdown、思考过程、引用
│  ├─ src/components/knowledge/       # 上传进度、资源表、块/索引状态
│  ├─ src/components/data/            # 数据盘点与格式选择
│  ├─ src/components/plans/           # 方案审阅、ResearcherReviewDialog、ModulePlanEditor、ModuleField
│  ├─ src/components/runs/            # 运行历史、审阅包入口与 Worker 状态
│  ├─ src/components/results/         # ResultBundle、解释、制品下载与 ZIP 交付中心
│  ├─ src/components/research-review/ # 工作流审阅、HITL、制品版本、证据/追踪 Dock
│  ├─ src/assets/iconsax-free.json    # 项目内静态 Iconsax Free 功能图标子集
│  ├─ src/stores/                     # workspace、chat、knowledge、researchReview 状态
│  └─ nginx.conf                      # 静态服务和同源 API 代理
├─ services/api/                      # Python 3.12、FastAPI、SQLAlchemy、Alembic
│  ├─ app/
│  │  ├─ main.py                      # HTTP/SSE 路由、项目隔离与安全门
│  │  ├─ analysis_module_catalog.py   # Skill registry -> 受控动态表单目录/配置生成
│  │  ├─ database.py                  # SQLAlchemy 表定义
│  │  ├─ db_migrations.py             # 迁移启动器
│  │  ├─ contracts/                   # Pydantic 研究/统计 Contract
│  │  ├─ state_service.py             # 统一 ProjectState / SessionState 与不可变快照
│  │  ├─ trace_events.py              # sse-event/v1 信封、事件脱敏与 timeline
│  │  ├─ agent_evaluations.py         # 黄金 Specialist 指标、版本化评测报告
│  │  ├─ prompts.py                   # 代码审阅下的 prompt key/version/hash
│  │  ├─ prompt_registry.py           # prompt_definitions 启动登记与审计
│  │  ├─ model_router.py              # 角色模型路由、fallback 与无敏感遥测
│  │  ├─ specialist_agents/           # 方法、数据、规划、解释、写作 Specialist
│  │  ├─ research_workflow.py         # Parent Graph + Postgres HITL checkpoint
│  │  ├─ method_reproduction.py        # 多文献 MethodSynthesis 与 ReproductionPlan
│  │  ├─ rag_*.py                     # RAG 图、检索、类型、embedding
│  │  ├─ document_parser.py           # PDF/DOCX/XLSX/HTML 清洗与三级分块
│  │  ├─ milvus_store.py              # Dense + Sparse Hybrid/RRF
│  │  ├─ artifact_versions.py         # 制品不可变版本索引及原始内容拒绝策略
│  │  ├─ result_delivery.py           # 受控制品 allow-list、ZIP manifest、下载边界
│  │  └─ worker.py                    # Redis 消费与结果导入
│  ├─ migrations/versions/            # 不可变 Alembic 迁移
│  └─ tests/                          # API、RAG、Agent、Contract、持久恢复回归
├─ services/embedding/                # 独立 BAAI/bge-m3 HTTP 服务
├─ services/worker/                   # Dockerfile.r 与 runtime Worker 镜像定义
├─ integrations/medical-analysis-skill/ # 被镜像化的医学统计 skill 快照
├─ scripts/bootstrap-internal-images.sh # 内部基础镜像初始化
├─ docs/                              # 分门别类的产品、架构、Agent、功能与开发文档
│  ├─ product/                        # MVP 范围、验收边界
│  ├─ architecture/                   # 当前实现、差距审查、目标目录演进
│  ├─ agent/                          # Agent 总体方案、审阅、评测、方法复现
│  ├─ features/                       # 数据导入、RAG/统计方案等功能契约
│  ├─ development/                    # 计划、发现与按日期进度记录
│  └─ assets/                         # 第三方素材来源与许可
├─ compose.yaml                       # 全部本地服务编排
└─ README.md                          # 唯一根目录说明与使用入口
```

## 关键边界

- `ProjectState` 和 `SessionState` 只保存项目制品引用、摘要、当前结构化意图、选择与 HITL；正文块、原始数据和模型输入输出不进入状态对象或版本索引。
- `MethodSynthesis` / `ReproductionPlan` 是独立、版本化的研究制品：前者并行汇总私有论文的结构化方法，后者仅把方法需求保守映射到 DatasetProfile；二者都不能确认或执行统计。
- SSE 使用兼容的 `sse-event/v1` 信封；token 为临时传输事件，持久 timeline 只保留脱敏操作事件。
- `research-agent-golden-v1` 以合成 Contract fixture 真实运行五类 Specialist，并以 suite hash、阈值和 append-only artifact 记录指标；`sse-sequence/v1` 对 wire 与回放 timeline 执行顺序验证。
- Prompt 是 Git 审阅的 code-owned 版本；模型路由可按角色的 `.env` JSON/覆盖变量配置，遥测从不保存密钥、输入或输出正文。
- Agent 只能使用受限读取/草案 Tool；`confirm` 与 `execute` 不属于 LLM Tool。
- 统计执行固定为 `inspect -> recommend -> validate -> human confirm -> Redis Worker -> skill`。
- HITL checkpoint 只保存资源标识、Contract 与决策；恢复时重新按 `project_id` 读取运行时上下文。
- 数据库结构仅由 Alembic 升级；LangGraph checkpointer 表由 `PostgresSaver` 管理。
- `artifact_versions` 仅保存 canonical JSON 的哈希、版本关系与安全元数据，不保存患者级行、文献块或 extracted text。
- 前端 Research Review Dock 只是 ProjectState / SessionState / SSE 的受限可视化投影：它可启动工作流、恢复 HITL、查阅制品和证据，但不能绕过“统计方案”页的独立执行确认。
- 数据盘点采用格式注册表，覆盖分隔文本、XLSX/XLS/XLSB/ODS、Parquet/Feather/Arrow/ORC、SPSS/Stata/SAS、R、ARFF、SQLite、HTML/XML 与 Avro；原始私有文件与规范化 `analysis.csv` 同时存放于项目卷，只有后者进入 Worker。多表容器必须显式选择数据表，无法可靠识别 DAT/TXT 分隔符时会拒绝而不猜测字段。
- 统计方案页面由后端医学统计 Skill registry 驱动，当前 19 个 ready 模块均有专用动态字段。浏览器只接收变量摘要和表单 schema；配置必须经参数白名单、变量绑定、确定性校验、人工确认和哈希门，不能直接编辑 YAML 或执行 R。
- 统计执行的正式确认是 `researcher-review/v1` 审阅包签名：数据范围、方法、风险三项确认与当前审阅包/方案哈希必须同时成立；API 和 Redis Worker 双重校验。结果交付只接受 Worker 声明且位于精确项目运行目录的制品，患者级/源数据及模型二进制文件均被排除。

详细模块索引见 [CURRENT_PROJECT_DIRECTORY.md](CURRENT_PROJECT_DIRECTORY.md)，目录演进方案见 [TARGET_REPOSITORY_ARCHITECTURE.md](TARGET_REPOSITORY_ARCHITECTURE.md)，动态统计表单见 [../features/DYNAMIC_STATISTICAL_PLAN_FORMS.md](../features/DYNAMIC_STATISTICAL_PLAN_FORMS.md)，前端审阅交互见 [../agent/FRONTEND_RESEARCH_REVIEW.md](../agent/FRONTEND_RESEARCH_REVIEW.md)，数据格式与安全边界见 [../features/DATA_INGESTION_FORMATS.md](../features/DATA_INGESTION_FORMATS.md)，状态治理细节见 [STATEFUL_AGENT_FOUNDATION.md](STATEFUL_AGENT_FOUNDATION.md)，阶段完成度见 [ARCHITECTURE_GAP_ANALYSIS.md](ARCHITECTURE_GAP_ANALYSIS.md)。
