# MedStatForge 本地部署与使用说明

MedStatForge（**Med + Stat + Forge**）是面向单个研究者本地部署的医学科研工作台。它将项目私有的文献、方法材料与研究数据组织为一条可检索、可审阅、可确认、可复现的 Agent + RAG + 医学统计分析链路。

本文件说明如何从公开源码仓库安全部署；完整架构与开发文档请从 [docs/README.md](docs/README.md) 进入。

## 1. 部署前准备

- Windows 11 + WSL2 Ubuntu 24.04（或兼容的 Linux Docker 环境）。
- Docker Desktop 已启用 WSL integration；命令行可执行 `docker compose`。
- 首次启动请预留至少 15 GB 磁盘空间：容器镜像、PostgreSQL/Milvus 卷，以及约 2.3 GB 的本地 BGE-M3 模型缓存都会保存在 Docker named volumes 中。
- 如需模型驱动的 Agent、查询改写、证据评分和论文式结果写作，准备一个 OpenAI-compatible API Key；不配置 Key 时，系统仍可运行安全的确定性 RAG、数据盘点、审阅和确认门。

> 不需要在宿主机安装 Python、Node.js、R、SPSS、Stata 或医学统计 Skill。运行时依赖均在项目 Docker 镜像内。

## 2. 获取源码与私有配置

```sh
git clone https://github.com/EXIST-D/MedStatForge.git
cd MedStatForge
cp .env.example .env
```

`.env` 仅存在于本机，已被 Git 忽略。请在其中填写自己的模型配置，例如：

```dotenv
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_API_KEY=请填写你自己的密钥
FAST_MODEL=deepseek-v4-flash
GRADE_MODEL=deepseek-v4-pro
AGENT_MODEL=deepseek-v4-pro
```

不要将 `.env`、真实文献、患者级数据、导出结果或 Docker named volume 打包、上传或提交。仓库中的 `.env.example` 仅是无密钥模板。

## 3. 启动

```sh
sh scripts/bootstrap-internal-images.sh
docker compose up --build -d
docker compose ps
```

启动完成后打开：<http://127.0.0.1:5173>

浏览器只访问该端口。Nginx 在 Docker 私有网络中将 `/api/` 转发到 API；PostgreSQL、Redis、Milvus、OCR、Embedding 和 Worker 不向宿主机公开端口。

首次启动会构建内部镜像；Embedding 服务会下载并缓存 `BAAI/bge-m3`。网络受限时模型下载可能耗时较长，待 `embedding` 的健康状态变为 healthy 后再进行语义检索验收。

## 4. 最小使用流程

1. 在网页中创建一个研究项目。
2. 在“知识库”上传 PDF、DOCX、XLSX、Markdown、代码或问卷说明等私有材料；系统解析、清洗、三级分块并建立混合索引。
3. 在“数据集”上传一个或多个研究数据文件。系统只展示行数、变量、缺失等聚合盘点；原始患者级行不会发送给 LLM。
4. 如有多文件研究，先在“数据包与组合方案”中明确每个文件的角色、连接键、时间关系与变量概念；此步骤不会合并原始数据。
5. 在“研究助手”以自然语言说明研究问题，或在“统计方案”选择由医学统计 Skill 提供的模块化表单。
6. 审阅研究方案、变量绑定、缺失处理、假设与方法选择，确认当前方案哈希。
7. 仅在明确确认后，Redis Worker 才会调用容器内固定快照的医学统计 Skill 执行分析；完成后在“结果与交付”审阅并下载安全交付包。

## 5. 数据、文献与执行边界

- 知识资源与数据集均按项目隔离。数据文件会被私有规范化为内部 `analysis.csv`，但 API、RAG Trace、ProjectState、SessionState 和 LLM 工具观察中只保存安全的聚合元数据、哈希与 ID。
- RAG 包含章节化 L1/L2/L3 切块、Dense + BM25 混合检索、RRF、可选 rerank、自动父块合并、一次查询改写、证据评分与可追踪 Trace。具体策略见 [docs/architecture/ARCHITECTURE_GAP_ANALYSIS.md](docs/architecture/ARCHITECTURE_GAP_ANALYSIS.md)。
- Agent 可以选择知识库检索、方法概要、数据盘点、方案草案和结果解释工具；它不能直接调用 `confirm`、`execute`、R、系统包管理器或患者级原始数据。
- `inspect → recommend → validate → human confirm → execute` 是不可绕过的安全链路。Worker 会检查方案哈希并保存审计制品。
- 支持的数据格式与安全限制见 [docs/features/DATA_INGESTION_FORMATS.md](docs/features/DATA_INGESTION_FORMATS.md)。

## 6. 常用运维命令

```sh
# 查看服务与日志
docker compose ps
docker compose logs -f api worker embedding

# 重建网页或 API
docker compose build web api
docker compose up -d --no-deps --force-recreate web api

# 停止服务（保留项目数据与模型缓存）
docker compose down

# 删除所有容器数据卷：不可恢复，请先确认已备份
docker compose down -v
```

## 7. 验证

API 测试在隔离 SQLite、关闭 Milvus/Embedding 的容器中运行：

```sh
docker run --rm \
  -e PYTHONPATH=/app \
  -e DATABASE_URL=sqlite:////tmp/medstatforge-tests.db \
  -e STORAGE_ROOT=/tmp/medstatforge-tests \
  -e MILVUS_ENABLED=false -e EMBEDDING_ENABLED=false \
  medstatforge-api:latest pytest -q tests
```

前端测试与构建：

```sh
docker compose build web
```

本仓库保留 `package.json`、`package-lock.json`、`requirements.txt`、Dockerfile 和 `compose.yaml`。它们是**声明性、无密钥的可复现构建清单**，不是已安装的依赖目录；`node_modules`、Python/R 环境、构建产物和模型权重不会提交。

## 8. 公开仓库安全约定

- 提交前运行 `git status --short`，确认 `.env`、数据与结果文件没有出现。
- 不将 API Key、Token、密码或个人文献/数据写入代码、文档、Issue、Commit message 或截图。
- 若密钥曾意外提交，立即在提供商控制台撤销并轮换；仅从 `.gitignore` 删除文件不足以清除 Git 历史。
- 本项目用于科研辅助与统计工程，不替代研究者的方案审阅、临床判断、伦理审批或最终学术责任。

## 9. 文档导航

- [项目总览](README.md)
- [工程文档目录](docs/README.md)
- [当前项目目录与职责](docs/architecture/CURRENT_PROJECT_DIRECTORY.md)
- [医学科研 AI Agent 架构方案](docs/agent/医学科研%20AI%20Agent%20完整架构与实施方案.md)
- [通用研究管线升级方案](docs/development/GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md)
