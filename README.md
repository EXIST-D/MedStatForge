# MedStatForge

`Med + Stat + Forge`：面向单个研究者本地部署的 Agent + RAG 医学统计研究工作台。它将私有文献、方法说明与数据盘点连接到可审阅、可确认、可复现的医学统计执行流程。

## 已实现 MVP 链路

1. 创建私有项目；资源、数据集、方案和运行状态保存于 PostgreSQL，原始文件及产物保存于 Docker named volume。
2. 上传 PDF、DOCX、XLSX、CSV、Markdown、R/Python 或纯文本，提取文本并按章节持久化切块。
3. 将资源块写入 Milvus 的稠密索引，并与项目内 BM25 通过 RRF 融合；Milvus 不可用时 API 明确返回 `lexical_fallback`。
4. 根据块级引用生成可审阅的 `MethodProfile`，不会把模型结论当作文献事实。
5. CSV、Excel、SPSS、Stata、SAS、R、Parquet/Feather/Arrow/ORC、SQLite、ARFF、HTML/XML 与 Avro 等表格数据只产生聚合盘点；原始患者级行不会包含在 profile 响应中。所有格式会被私有地规范化为内部 CSV，再交给 Worker。
6. Redis Worker 运行仓库内固定的 `medical-analysis-orchestrator` 快照的 `inspect → recommend → confirm → execute` 脚本；未经确认的方案不能执行。
7. Vue 3 源码提供项目、知识库、数据盘点、自然语言方案入口、由医学统计 Skill 驱动的模块化方案审阅、确认门和运行状态界面。

数据格式、上限、多表选择和拒绝格式见 [docs/features/DATA_INGESTION_FORMATS.md](docs/features/DATA_INGESTION_FORMATS.md)。

## 文档导航

完整文档入口见 [docs/README.md](docs/README.md)：包含产品边界、当前/目标架构、Agent 设计、功能契约、开发记录与第三方素材许可。根目录只保留本 README；说明性 Markdown 不再与部署配置、服务代码混放。

## 启动

在 WSL Ubuntu 中执行：

```sh
cd /home/exist/workspace/MedStatForge
sh scripts/bootstrap-internal-images.sh
docker compose up --build -d
```

打开 `http://localhost:5173`。浏览器仅访问该端口，Nginx 会在 Compose 私有网络中把 `/api/` 转发至 API；API、PostgreSQL、Redis 与 Milvus 不暴露宿主机端口。

> 医学统计 skill 已固定快照于 `integrations/medical-analysis-skill/` 并复制到 Worker 镜像；运行时不挂载或调用宿主机 skill、Python 或 R 环境。升级 skill 时应更新此快照、重新构建镜像并审阅变更。

## 执行边界

- API 不运行 R；所有耗时统计工作只能在独立 Worker 中进行。
- `recommend` 只执行只读盘点与建议。研究者必须在方案界面补齐变量角色、缺失策略、模块与所有 `decisions_required`，然后明确确认。
- Worker 只调用已有 skill 脚本，不复制或绕过其确认/指纹校验。
- 真实报告、表格和图只会在 `run_pipeline.py` 成功后被登记为产物；失败记录会保留日志尾部，不会伪造结果。

## 服务

| 服务 | 用途 |
| --- | --- |
| `web` | Vue 3/Vite 构建的浏览器工作台 |
| `api` | FastAPI、SQLAlchemy、项目边界与查询 API |
| `worker` | Redis 消费者、全容器 R 4.4.2 医学 skill 适配与真实结果导入 |
| `postgres` | 持久化元数据 |
| `redis` | 运行队列 |
| `milvus` + `etcd` + `minio` | 私有项目级向量检索 |

## 验证

API 回归测试（仅容器内执行，使用 SQLite 和 Milvus 降级模式）:

```sh
docker compose run --rm --no-deps \
  -e DATABASE_URL=sqlite:////tmp/medstatforge-container-tests.db \
  -e STORAGE_ROOT=/tmp/medstatforge-container-tests \
  -e MILVUS_ENABLED=false api python -m unittest tests/test_api.py -q
```

完整 R 执行镜像是默认 Worker。若需显式重建：

```sh
sh scripts/bootstrap-internal-images.sh
docker compose build worker
docker compose up -d --force-recreate worker
```

`bootstrap-internal-images.sh` 从 Canonical OCI Ubuntu rootfs 和官方 Node 发行包构建项目内部基础镜像；API、Worker、前端构建与 skill 运行均不会调用宿主机 Node、Python、R 或 SuperMew 环境。构建状态和验收记录在 [docs/development/PROGRESS.md](docs/development/PROGRESS.md) 与 [docs/development/TASK_PLAN.md](docs/development/TASK_PLAN.md)。

## RAG 模型配置（可选）

默认工作台可在没有模型凭据的情况下安全运行：上传、清洗、三级分块、项目内检索和 Trace 均可用；Trace 会标示 `hash_fallback` 与 `not_configured`，不会把降级路径伪装成模型结果。

如需启用 DeepSeek 的复杂度规划、证据评分、一次改写、会话型主 Agent 与 HITL，请将 `.env.example` 复制为未提交的 `.env`，在其中设置 `OPENAI_API_KEY`、`FAST_MODEL`、`GRADE_MODEL` 和 `AGENT_MODEL`，然后重建 API。密钥不得写入 Compose 文件、源代码或镜像。

## 会话型研究 Agent

研究助手默认按项目保存会话、消息、有限历史摘要和待恢复的 HITL 状态。每轮都经过统一的 LangGraph 主图，并可按需使用五类项目私有工具：知识库检索、聚合数据盘点、MethodProfile 摘要、统计方案草案和已导入结果解释。浏览器通过同源 SSE 接收 `agent_step`、`tool_call`、`token`、`trace`、`hitl_request` 与完成事件。

`confirm` 和 `execute` 不属于 Agent 工具；它们只能在表单化方案审阅后，经过既有确认端点与 Redis Worker 执行。若未配置模型，系统保留相同的私有 RAG、会话、Trace 与确认门，但使用确定性安全回退。

本地 `BAAI/bge-m3` 由私有 `embedding` Docker 服务运行；其 Python/PyTorch 环境和模型权重都存于 Docker 命名卷，API 仅经 Compose 内网访问。首次启动会下载模型；服务不可用时 Trace 显示 `hash_fallback` 和原因，而不会伪装为语义向量结果。

国内网络默认使用阿里云 PyPI 下载通用 Python 依赖、ModelScope 下载 `BAAI/bge-m3` 的配置与分词器；CPU-only PyTorch `2.6.0+cpu` 则通过 PyTorch CPU wheel 源获取，以满足安全加载权重的最低版本要求。首次权重约 2.27 GB，下载可安全续传到 `medstatforge_embedding_model_cache` 命名卷；完成后重启不会重新下载。服务启动命令由 Compose 固定为 `python entrypoint.py`，避免本地修复镜像留下临时构建命令。

### RAG 索引升级

已有项目资源可在部署新镜像后调用 `POST /api/projects/{project_id}/knowledge/reprocess`：原始私有文件不会移动，仅重建派生的 L1/L2/L3 块与完整元数据，并写入版本化 Milvus Hybrid collection。随后可调用 `POST /api/projects/{project_id}/knowledge/reindex` 重建全部 L3 叶节点索引。
