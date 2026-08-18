# MedStatForge 项目结构与技术栈

> 更新：2026-08-19。本文只描述仓库中实际存在且已接入运行时的模块；未来拆分设想不再伪装成当前目录。

## 运行架构

```text
Vue 3 Workbench (Nginx)
  -> FastAPI API
     -> PostgreSQL: 业务元数据、会话、工作流、制品版本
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
│  ├─ src/components/{data,plans,runs}/ # 数据盘点、审阅方案、运行历史
│  ├─ src/stores/                     # workspace、chat、knowledge 状态
│  └─ nginx.conf                      # 静态服务和同源 API 代理
├─ services/api/                      # Python 3.12、FastAPI、SQLAlchemy、Alembic
│  ├─ app/
│  │  ├─ main.py                      # HTTP/SSE 路由、项目隔离与安全门
│  │  ├─ database.py                  # SQLAlchemy 表定义
│  │  ├─ db_migrations.py             # 迁移启动器
│  │  ├─ contracts/                   # Pydantic 研究/统计 Contract
│  │  ├─ specialist_agents/           # 方法、数据、规划、解释、写作 Specialist
│  │  ├─ research_workflow.py         # Parent Graph + Postgres HITL checkpoint
│  │  ├─ rag_*.py                     # RAG 图、检索、类型、embedding
│  │  ├─ document_parser.py           # PDF/DOCX/XLSX/HTML 清洗与三级分块
│  │  ├─ milvus_store.py              # Dense + Sparse Hybrid/RRF
│  │  ├─ artifact_versions.py         # 制品不可变版本索引
│  │  └─ worker.py                    # Redis 消费与结果导入
│  ├─ migrations/versions/            # 不可变 Alembic 迁移
│  └─ tests/                          # API、RAG、Agent、Contract、持久恢复回归
├─ services/embedding/                # 独立 BAAI/bge-m3 HTTP 服务
├─ services/worker/                   # Dockerfile.r 与 runtime Worker 镜像定义
├─ integrations/medical-analysis-skill/ # 被镜像化的医学统计 skill 快照
├─ scripts/bootstrap-internal-images.sh # 内部基础镜像初始化
├─ docs/                              # 方案、差距分析、当前目录
├─ compose.yaml                       # 全部本地服务编排
├─ MVP_SPEC.md                        # 已冻结 MVP 边界
├─ findings.md / task_plan.md         # 设计发现与长期计划
└─ progress.md                        # 按日期记录的实施与验收日志
```

## 关键边界

- Agent 只能使用受限读取/草案 Tool；`confirm` 与 `execute` 不属于 LLM Tool。
- 统计执行固定为 `inspect -> recommend -> validate -> human confirm -> Redis Worker -> skill`。
- HITL checkpoint 只保存资源标识、Contract 与决策；恢复时重新按 `project_id` 读取运行时上下文。
- 数据库结构仅由 Alembic 升级；LangGraph checkpointer 表由 `PostgresSaver` 管理。
- `artifact_versions` 仅保存 canonical JSON 的哈希、版本关系与安全元数据，不保存患者级行。

详细模块索引见 [docs/CURRENT_PROJECT_DIRECTORY.md](docs/CURRENT_PROJECT_DIRECTORY.md)，阶段完成度见 [docs/ARCHITECTURE_GAP_ANALYSIS.md](docs/ARCHITECTURE_GAP_ANALYSIS.md)。
