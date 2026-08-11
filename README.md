# MedStatForge

`Med + Stat + Forge`：面向单个研究者本地部署的 Agent + RAG 医学统计研究工作台。它将私有文献、方法说明与数据盘点连接到可审阅、可确认、可复现的医学统计执行流程。

## 已实现 MVP 链路

1. 创建私有项目；资源、数据集、方案和运行状态保存于 PostgreSQL，原始文件及产物保存于 Docker named volume。
2. 上传 PDF、DOCX、XLSX、CSV、Markdown、R/Python 或纯文本，提取文本并按章节持久化切块。
3. 将资源块写入 Milvus 的稠密索引，并与项目内 BM25 通过 RRF 融合；Milvus 不可用时 API 明确返回 `lexical_fallback`。
4. 根据块级引用生成可审阅的 `MethodProfile`，不会把模型结论当作文献事实。
5. CSV 数据只产生聚合盘点；原始患者级行不会包含在 profile 响应中。
6. Redis Worker 运行外部 `medical-analysis-orchestrator` 的 `inspect → recommend → confirm → execute` 脚本；未经确认的方案不能执行。
7. Vue 3 工作台提供项目、知识库、数据盘点、自然语言方案入口、确认门和运行状态界面。

## 启动

在 WSL Ubuntu 中执行：

```sh
cd /home/exist/workspace/MedStatForge
docker compose up --build -d
```

打开 `http://localhost:5173`，API 健康检查为 `http://localhost:8000/health`。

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
| `worker` | Redis 消费者、R 4.4 与医学 skill 适配 |
| `postgres` | 持久化元数据 |
| `redis` | 运行队列 |
| `milvus` + `etcd` + `minio` | 私有项目级向量检索 |

## 验证

轻量 API 回归测试（使用 SQLite 和 Milvus 降级模式）:

```sh
cd services/api
DATABASE_URL=sqlite:////tmp/medstatforge-test.db STORAGE_ROOT=/tmp/medstatforge-test PYTHONPATH=. \
  /home/exist/workspace/SuperMew/.venv/bin/python -m unittest tests/test_api.py -q
```

Docker 全栈验证需等待所有镜像构建成功后运行；构建状态和已知环境问题记录在 `progress.md` 与 `task_plan.md`。
