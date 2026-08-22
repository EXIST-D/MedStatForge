# MedStatForge — 医学统计 Agent + RAG 研究工作台

> **Med + Stat + Forge**：把私有文献、研究数据与统计方法锻造成可审阅、可确认、可复现的分析工程。

MedStatForge 是面向**单个研究者本地部署**的医学科研工作台。它不是只提供答案的聊天界面：研究者可以上传私有文献、问卷说明、编码手册和多份研究数据；系统在项目边界内完成 RAG、方法提取、数据盘点、统计方案编排、人工审阅、Worker 执行与结果交付。

所有服务以 Docker 容器运行。宿主机不需要安装 Python、Node.js、R、SPSS、Stata、SAS 或医学统计 Skill。

---

## 目录

- [核心能力](#核心能力)
- [技术栈](#技术栈)
- [系统架构](#系统架构)
- [环境要求](#环境要求)
- [快速开始](#快速开始)
  - [第 1 步：获取代码](#第-1-步获取代码)
  - [第 2 步：配置本地环境变量](#第-2-步配置本地环境变量)
  - [第 3 步：构建内部基础镜像并启动](#第-3-步构建内部基础镜像并启动)
  - [第 4 步：确认服务状态](#第-4-步确认服务状态)
- [首次使用流程](#首次使用流程)
- [RAG、Agent 与统计执行边界](#ragagent-与统计执行边界)
- [常用运维与验证](#常用运维与验证)
- [常见问题](#常见问题)
- [目录结构](#目录结构)
- [开发约定与安全发布](#开发约定与安全发布)
- [进一步文档](#进一步文档)

---

## 核心能力

### 1. 项目私有知识库与通用 RAG

- 支持 PDF、DOCX、XLSX、CSV、Markdown、HTML、代码、量表说明等资料上传；资源仅归属于当前研究项目。
- 文档经过 Unicode 清洗、章节定位、L1/L2/L3 三级父子分块与完整元数据链路（文件、页码、章节、父块、根块、块索引）。
- 使用本地 `BAAI/bge-m3` Dense Embedding、Milvus BM25 Sparse Vector、Dense + Sparse 原生 Hybrid Search 与 RRF 融合。
- 默认从 L3 叶节点召回候选，按需 rerank；同一父块命中达到阈值后自动合并为 L2/L1 上下文。
- 支持一次 Query Rewrite、证据质量评分、复杂问题子问题扇出、断言级引用、来源跳转与完整 RAG Trace。
- 文献方法结论以 chunk ID 为证据锚点；当证据不足、冲突或未报告时，系统会显式降低置信度，而不是把推测写成事实。

### 2. 会话型研究 Agent

- LangGraph 主图负责项目上下文、复杂度路由、工具选择、RAG、回答合成与跨进程 HITL 恢复。
- 主 Agent 可按需调用项目私有工具：知识库检索、MethodProfile、数据盘点、统计方案草稿、方法综合、复现映射与结果解释。
- 保存 ProjectState、SessionState、会话标题、持久摘要、消息历史、Artifact Version 和待恢复 HITL 状态。
- 浏览器通过 SSE 实时接收 token、工具调用、检索 Trace、路由、错误与 HITL 事件；前端可查看审阅轨迹和引用上下文。
- `confirm`、`execute`、R 执行、系统包管理和患者级原始行均**不是** Agent Tool；模型不能绕过研究者确认门。

### 3. 文献方法综合与可审阅复现

- 从单篇或多篇论文中抽取 MethodProfile，建立统计方法、软件、参数、样本、变量、缺失处理和报告要求的结构化概要。
- 对多篇文献做 map/reduce 综合，保留支持与冲突证据，生成可审阅的 MethodSynthesis 与 ReproductionPlan。
- 方法复现映射将“文献要求”映射到“本项目数据可获得变量、待确认参数与不可复现限制”，不会把某篇论文的方法固化为唯一可选方法。

### 4. 多文件数据盘点与组合研究范围

- 支持 CSV/TSV/DAT/JSON、Excel、SPSS、Stata、SAS、R、Parquet/Feather/Arrow/ORC/Avro、SQLite、ARFF、HTML/XML 等常见数据格式。
- 原始来源在项目私有卷中保留；所有可执行路径统一使用容器内规范化的 UTF-8 `analysis.csv`。
- API 和模型只能看到行数、列数、变量名、类型、缺失等聚合盘点，不能读取患者级行值。
- 数据集可按项目内文件夹整理；可建立 DataBundle，明确多个文件的角色、连接键、基数、时间关系和变量概念。
- 组合方案可编排多个子分析；系统只输出安全的连接聚合审计，不会在网页或 Agent 中暴露合并后的行级数据。

### 5. 医学统计 Skill 与审阅—执行—交付闭环

- Worker 调用固定快照的 `medical-analysis-orchestrator`，保持 `inspect → recommend → validate → human confirm → execute` 链路。
- 统计方案页由后端模块目录驱动，针对可用医学统计模块生成专用动态表单，而非把研究设计锁定为单一 Logistic 或关联分析场景。
- 方案哈希、人工确认、Redis 任务、Skill 输入、结果导入、解释、Artifact Version 与 ZIP 交付包全程可审计。
- 结果页只显示通过质量门的汇总结果、安全表格、图形和交付制品；不会导出原始数据或患者级清洗数据。
- 网络分析等方法的 R 运行、中文图形字体、黑白学术报告和 LLM 辅助结果写作均在容器内受控执行。

---

## 技术栈

| 层级 | 技术与职责 |
| --- | --- |
| 前端 | Vue 3 + TypeScript + Pinia + Vite；研究助手、知识库、数据盘点、模块化统计方案、审阅、结果交付 |
| API | FastAPI + SQLAlchemy 2 + Pydantic；项目边界、REST API、SSE、Agent 编排、RAG 路由 |
| 状态与迁移 | PostgreSQL 16 + Alembic；ProjectState、SessionState、Artifact Version、审阅与运行审计 |
| RAG | LangChain Loader、三级分块、Milvus 2.5 Dense/Sparse Hybrid Search、BM25、RRF、可选 rerank |
| Agent | LangGraph、LangChain Tool Calling、模型路由、Prompt 版本与 SSE Thinking Trace |
| 模型 | 私有 Docker `BAAI/bge-m3` Embedding；任意 OpenAI-compatible 对话模型（默认兼容 DeepSeek） |
| 异步执行 | Redis 7 + 独立 Python Worker；Worker 只负责经过确认的任务 |
| 医学统计 | 容器化 R 4.4 + 固定快照 `medical-analysis-orchestrator` Skill |
| 文档解析 | PDF/DOCX/XLSX/HTML 解析、OCR 服务、结构化章节化与质量状态 |
| 容器编排 | Docker Compose；Nginx 同源 `/api/` 代理、named volumes 私有持久化 |

---

## 系统架构

```text
浏览器
  │  http://127.0.0.1:5173
  ▼
web · Vue 3 / Nginx
  │  同源 /api + SSE
  ▼
api · FastAPI ───────────────────────────────────────────┐
  │                                                        │
  ├─ ProjectState / SessionState / Artifact Version ── PostgreSQL
  ├─ 会话与执行队列 ───────────────────────────────── Redis
  ├─ 项目私有文件与派生产物 ───────────────────── named volume
  ├─ 文档解析质量 / OCR ─────────────────────────── OCR service
  ├─ Dense Embedding ─────────────────────────────── bge-m3 service
  └─ Dense + BM25 Hybrid Retrieval ──────────────── Milvus + etcd + MinIO

api ── 已确认的方案哈希 ──► Redis Worker ──► 医学统计 Skill（R 4.4）
                                      │
                                      └── 安全结果、图形、报告、审计制品
                                                │
                                                ▼
                                          结果与交付中心
```

默认只有 `web` 映射到宿主机 `127.0.0.1:5173`。数据库、队列、向量库、模型服务、OCR 和 Worker 均位于 Compose 私有网络中。

---

## 环境要求

| 项目 | 建议 | 说明 |
| --- | --- | --- |
| 操作系统 | Windows 11 + WSL2 Ubuntu 24.04，或兼容 Linux | 推荐在 WSL 的项目目录中执行命令 |
| Docker | Docker Desktop（启用 WSL integration）或 Docker Engine | 必须支持 `docker compose` |
| 磁盘 | 至少 15 GB 可用空间 | 包含镜像、PostgreSQL/Milvus 卷与约 2.3 GB BGE-M3 缓存 |
| 内存 | 建议 8 GB 以上 | 首次解析、OCR、Embedding 和 R 分析会并行占用内存 |
| 网络 | 首次构建与模型下载需要 | 后续可复用 Docker named volumes 中的缓存 |
| 模型 Key | 可选 | 用于模型驱动 Agent、改写、证据评分和学术报告写作；无 Key 仍可使用确定性安全回退 |

> 宿主机无须安装 Python、Node.js、R 或统计软件。请不要把宿主机的 R/Skill/虚拟环境挂载给容器。

---

## 快速开始

### 第 1 步：获取代码

```sh
git clone https://github.com/EXIST-D/MedStatForge.git
cd MedStatForge
```

### 第 2 步：配置本地环境变量

```sh
cp .env.example .env
```

`.env` 仅供本机 Docker Compose 使用，已被 Git 忽略。若需要真实模型调用，请编辑该文件并填写自己的 Key：

```dotenv
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_API_KEY=请填写你自己的密钥
FAST_MODEL=deepseek-v4-flash
GRADE_MODEL=deepseek-v4-pro
AGENT_MODEL=deepseek-v4-pro
```

不配置 Key 时，请保留 `OPENAI_API_KEY` 为空。系统会明确标记模型未配置或降级状态，不会伪造模型结果。

### 第 3 步：构建内部基础镜像并启动

```sh
sh scripts/bootstrap-internal-images.sh
docker compose up --build -d
```

该过程会构建 API、Web、OCR、Embedding 与 R Worker 镜像。Embedding 容器首次启动会下载 `BAAI/bge-m3` 并把模型缓存到 Docker named volume；下载完成后重启不会重复下载。

### 第 4 步：确认服务状态

```sh
docker compose ps
docker compose logs -f api worker embedding
```

打开 <http://127.0.0.1:5173>。如果 `embedding` 仍在首次下载模型，可先使用上传、解析、分块、词法检索、数据盘点和方案审阅；Trace 会展示当前检索能力。

---

## 首次使用流程

1. **创建项目**：进入网页后建立一个研究项目。知识、数据、会话、方案、结果和制品均在项目内隔离。
2. **导入知识材料**：在“知识库”上传论文、指南、量表说明、编码表或相关代码；观察解析、章节化、分块、父块入库和索引状态。
3. **上传研究数据**：在“数据集”上传一个或多个表格；可创建文件夹整理基线、随访、结局或量表资料。展开数据集仅查看安全聚合盘点。
4. **声明多文件范围**：多个数据文件需要在“数据包与组合方案”中显式指定角色、连接键、基数、时间对齐和变量概念；不要假定系统会自动拼接文件。
5. **提出研究问题**：在“研究助手”用自然语言描述目标，或在“统计方案”页选择数据集、创建方案并填写专用模块表单。
6. **审阅证据与方案**：查看引用来源、检索 Trace、方法综合、变量绑定、缺失策略、分析参数、风险提示与待决事项。
7. **确认并执行**：研究者确认当前方案哈希后，Redis Worker 才能调用 R Skill。Agent 和网页都不能跳过这一步。
8. **结果与交付**：在“结果与交付”审阅已导入的结果对象、表格、图形、说明、Artifact Version 与安全 ZIP 交付包。

---

## RAG、Agent 与统计执行边界

### RAG 的职责

RAG 负责给出有来源、可追溯的文献证据和方法线索：检索哪一段、为何合并父块、是否使用 rerank、证据是否足以回答、是否需要澄清，都应出现在 Trace 中。RAG 不替代研究者对文献原文、适用人群和方法学前提的判断。

### Agent 的职责

Agent 负责理解研究者问题、在单轮预算内选择合适工具、组织 RAG/数据盘点/方案草稿/结果解释，并通过 SSE 暴露过程。它可以建议方法，但不能把某个测试案例或某篇论文的方法硬编码为唯一正确路径。

### Tooling 的职责

医学统计 Skill 是可替换的专业 Tooling。它接收已确认、版本化、最小权限的执行输入，输出受审计的结果制品。Skill 不承担项目对话记忆、文献真伪判断或用户授权；这些由平台的项目状态、Agent、审阅包和确认门负责。

### 人工确认不可绕过

```text
inspect → recommend → validate → 人工审阅并确认方案哈希 → Redis Worker → execute → 导入结果
```

任何一环不满足，系统应停在可解释状态，而不是伪造完成或悄悄执行统计模型。

---

## 常用运维与验证

```sh
# 服务状态与日志
docker compose ps
docker compose logs -f api worker embedding ocr

# 重建指定服务
docker compose build api web worker
docker compose up -d --no-deps --force-recreate api web worker

# 停止服务；保留项目数据与模型缓存
docker compose down

# 删除所有 Docker named volume：不可恢复，请先完成备份
docker compose down -v
```

API 回归测试（隔离 SQLite，关闭 Milvus/Embedding）：

```sh
docker run --rm \
  -e PYTHONPATH=/app \
  -e DATABASE_URL=sqlite:////tmp/medstatforge-tests.db \
  -e STORAGE_ROOT=/tmp/medstatforge-tests \
  -e MILVUS_ENABLED=false \
  -e EMBEDDING_ENABLED=false \
  medstatforge-api:latest pytest -q tests
```

前端测试与生产构建：

```sh
docker compose build web
```

> 仓库保留 `package.json`、`package-lock.json`、`requirements.txt`、Dockerfile 和 `compose.yaml`。它们是无密钥的**声明性构建清单**，并非已安装依赖；`node_modules`、虚拟环境、模型权重和构建产物不会提交。

---

## 常见问题

### Q：网页无法打开或 API 请求失败？

先执行 `docker compose ps`，确认 `web` 与 `api` 为运行状态；网页地址应为 `http://127.0.0.1:5173`。查看 `docker compose logs -f web api`，不要把数据库端口暴露到公网来“解决”连接问题。

### Q：首次检索较慢、Trace 显示 Embedding 不可用？

首次 `BAAI/bge-m3` 下载约 2.3 GB。用 `docker compose logs -f embedding` 查看下载和健康检查状态。模型未就绪时系统会显示 `hash_fallback` 或词法降级，不会假装已完成语义向量检索。

### Q：上传多工作表 Excel 或 SQLite 后要求选择数据表？

这是有意设计。系统不会猜测你要使用哪个工作表或数据库表；在数据盘点页填写服务端返回的 `source_name` 后重新解析，选择会成为可审计元数据。

### Q：为什么 Agent 不能直接运行统计分析？

统计执行必须绑定已审阅的变量、方法、参数和方案哈希。只有研究者确认后，Worker 才会调用 Skill，避免自然语言对话绕过研究设计与审计要求。

### Q：删除数据文件夹会删除研究数据吗？

不会。文件夹仅是项目内的分类元数据；删除文件夹会把成员数据集移回“未分类”，不会复制、移动或删除私有源文件和规范化数据。

### Q：如何重建已上传文献的 RAG 索引？

部署新镜像后可调用项目级 `knowledge/reprocess` 重建派生的 L1/L2/L3 块，再调用 `knowledge/reindex` 重建 Hybrid collection。原始私有文件不会移动。详细策略见架构文档。

### Q：如何升级数据库模式？

应用模式由 Alembic 管理。新增表或字段必须新增迁移，不要恢复使用 `create_all()` 修改已经存在的项目数据库。

---

## 目录结构

```text
MedStatForge/
├── apps/
│   └── web/                         # Vue 3 工作台与前端测试
│       └── src/
│           ├── components/           # 对话、知识库、数据、方案、审阅、结果组件
│           ├── stores/               # Pinia 项目、知识、审阅状态
│           └── utils/                # API、Markdown、图标等客户端基础设施
├── services/
│   ├── api/                          # FastAPI、LangGraph、RAG、状态、迁移与 API 测试
│   │   ├── app/
│   │   │   ├── contracts/            # ProjectState、SessionState、SSE、Artifact 契约
│   │   │   └── specialist_agents/    # 方法、数据、方案、解释、写作专用 Agent
│   │   ├── migrations/               # Alembic 版本迁移
│   │   └── tests/
│   ├── worker/                       # Redis Worker 与 R 运行时 Dockerfile
│   ├── embedding/                    # 私有 BGE-M3 Embedding HTTP 服务
│   └── ocr/                          # 私有 OCR 服务
├── integrations/
│   └── medical-analysis-skill/       # 固定快照的医学统计 Skill、R 模块和测试
├── docker/                           # 内部 Node / Ubuntu 基础镜像定义
├── scripts/                          # 内部镜像构建与维护脚本
├── docs/                             # 架构、功能、方案、评测和开发记录
├── compose.yaml                      # 完整本地 Docker Compose 编排
├── .env.example                      # 无密钥的环境变量模板
├── README.md                         # 项目总览
└── REMADE.md                         # 本部署与使用说明
```

---

## 开发约定与安全发布

- 项目采用本地优先、单研究者私有部署；多用户认证、云端租户隔离和服务器治理不属于当前版本的默认承诺。
- 后端状态变更通过 Alembic 迁移；重要研究对象写入 append-only Artifact Version 和 ProjectState 快照。
- API 不执行 R；只有 Worker 能在容器内调用固定快照的医学统计 Skill。
- 测试、模型、Prompt 与 E2E/SSE 顺序回归用于防止 Agent/RAG 的行为回退，不应把测试案例当作临床结论。
- 真实密钥只放入未提交的 `.env`；真实文献、数据、结果、Docker volumes、`node_modules`、模型权重和构建产物均不得提交。
- 若密钥曾进入 Git 历史，应立即在供应商侧撤销并轮换。仅删除文件或补充 `.gitignore` 不能移除历史中的凭据。
- 本项目用于科研辅助与统计工程；研究者仍需对研究设计、方法前提、伦理合规、临床解释与最终学术结论负责。

---

## 进一步文档

- [项目总览](README.md)
- [工程文档导航](docs/README.md)
- [当前项目目录与职责](docs/architecture/CURRENT_PROJECT_DIRECTORY.md)
- [医学科研 AI Agent 完整架构与实施方案](docs/agent/医学科研%20AI%20Agent%20完整架构与实施方案.md)
- [通用研究管线升级方案](docs/development/GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md)
- [RAG 架构差距与策略](docs/architecture/ARCHITECTURE_GAP_ANALYSIS.md)
- [数据格式与安全规范化](docs/features/DATA_INGESTION_FORMATS.md)
- [审阅—结果—下载闭环](docs/features/REVIEW_RESULT_DELIVERY.md)
