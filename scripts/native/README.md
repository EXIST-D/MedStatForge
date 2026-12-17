# Linux 原生开发

在已经完成本地恢复的 MedStatForge 仓库根目录执行。入口管理本机用户进程，使用仓库下的运行时、数据和模型。它不会从空白 Git 克隆安装服务，也不会在启动失败时覆盖数据或自动切换到空库。

```sh
python3 scripts/native/manage.py start
python3 scripts/native/manage.py health
python3 scripts/native/manage.py check-r
```

工作台位于 [http://127.0.0.1:15173](http://127.0.0.1:15173)。远程开发时可在自己的电脑运行 `ssh -N -L 127.0.0.1:15173:127.0.0.1:15173 用户名@服务器`，随后访问同一地址。应用面向可信的单用户环境，无多用户认证。回环端口对同一主机上的其他用户也可能可达。请勿公开转发端口。

## 常用操作

| 目的 | 在项目根目录执行 |
| --- | --- |
| 查看各进程 | `python3 scripts/native/manage.py status` |
| 查看向量服务组 | `python3 scripts/native/manage.py vector status` |
| 重新载入后端代码 | `python3 scripts/native/manage.py restart api worker` |
| 只载入模型配置 | `python3 scripts/native/manage.py restart api` |
| 查看日志 | `tail -n 60 data/.native/full/logs/api.log` |
| 完整停止 | `python3 scripts/native/manage.py stop` |
| 临时库 API 回归 | `python3 scripts/native/manage.py test-api` |
| 单项 API 测试 | `python3 scripts/native/manage.py test-api tests/test_native_retrieval.py` |
| 前端测试和生产构建 | `npm --prefix apps/web test` 和 `npm --prefix apps/web run build` |

前端由 Vite 热更新。修改 `scripts/native/service.py` 后重启涉及的进程，修改编排参数后先 `stop` 再 `start`。Supervisor 在后台运行，重启主机后手动执行 `start`。冷启动会等待数据库、Milvus、Neo4j、HTTP 和一次 BGE-M3 实际推理。若启动未就绪，检查 `logs/stack.log`、`logs/vector.log` 和各进程同名日志。等待统计任务结束后再停 Worker。不要用旧 SQLite 预览占用同一 Web/API 端口。

## 服务与目录

| 进程 | 监听或连接方式 | 作用 |
| --- | --- | --- |
| Vite / FastAPI | 127.0.0.1 的 15173 / 18000 | 同源代理 `/api`、SSE 和 `/health` |
| PostgreSQL / Redis | 私有目录 `run/` 下的 Unix socket | 业务库、检查点、任务队列、检索缓存 |
| Worker | Redis 阻塞消费 | 统计建议、确认复核、R 统计执行、报告生成和后台同步 |
| Embedding / OCR / Vision | 127.0.0.1 的 18080 / 18090 / 18091 | BGE-M3、Tesseract、图片隐私与描述 |
| Milvus | 127.0.0.1 的 19530 | 文献、记忆、图片证据分集合，etcd 与 MinIO 仅在独立网络命名空间中可见 |
| Neo4j | 127.0.0.1 的 17687 | Bolt 协议，存储已批准记忆的来源图，HTTP 关闭 |

`scripts/native/manage.py` 生成 Supervisor 配置，`service.py` 启动各进程。需要 Linux 用户命名空间、Bubblewrap、Node.js、Java、Python 3.12、`apps/web/node_modules`、`data/.native/.venv` 及本机已准备的 `data/.native/full/`。Bubblewrap 将项目文件映射为历史路径 `/var/lib/medstatforge`，将 R 和 Skill 映射到 `/opt`，以便旧方案、运行目录和文件引用继续有效。该映射不修改宿主机的系统安装，也不构成不可信代码沙箱。

- `full/state/` 保存工作数据库、项目文件、模型和派生索引。原始备份独立保存在 `data/.migration/`。两处都受 Git 忽略规则保护，清理构建产物时应保留。
- `full/runtime/` 保存原生二进制、依赖和字体。`check-r` 读取所有模块的 `module.yml`，核对入口、必需包和版本。运行中不自动安装 R 包。
- `full/conf/` 保存本机配置与私有凭据。只在 `full/conf/models.env` 设置 `OPENAI_BASE_URL`、`OPENAI_API_KEY`、`FAST_MODEL`、`GRADE_MODEL`、`AGENT_MODEL`。核实服务商和模型名后再填密钥。此文件只由 API 显式读取。存在本地重排权重时默认启用本机重排。配置外部模型或远程重排前需确认可以发送对应的查询和证据片段。
- `full/logs/` 和 `full/run/` 保存本机日志和进程状态。`full/checks/` 保存核验记录及仅用于迁移的辅助程序，日常启动不运行这些程序。

## 依赖维护

本机使用 Python 3.12、Node.js 24、Java 21、R 4.4.2。API 及 Worker 的 Python 依赖依据 `services/api/requirements.txt` 管理，可通过 `uv pip check --python data/.native/.venv/bin/python` 检查。前端依赖由 `apps/web/package-lock.json` 锁定。模型与 OCR 进程还有独立的 `full/runtime/ml` 库目录，不能只靠 API 的依赖清单重建。

统计包按 `integrations/medical-analysis-skill/modules/*/module.yml` 和 Worker 基础清单检查。迁移时使用 Posit CRAN 的 Ubuntu noble 2026-09-01 快照，已装包版本保存在 `data/.native/full/checks/r-package-versions.tsv`，本次补装的源码包归档保存在同级 `cran/`。R 运行时目录为 `data/.native/full/runtime/stats/opt/R`，在服务内只读。更新时先停 Worker，在运行时副本中准备并验证变更，保留可退回的原版本，重新运行 `check-r` 与受影响模块的合成测试。

## 数据保护与复核

PostgreSQL 保存项目归属、解析版本、方案哈希及记忆审批。Milvus 与 Neo4j 是可重建的派生数据。当前版本使用新建的 `medstatforge_chunks_native_v1` 和 `medstatforge_memory_native_v1`，项目激活的独立集合优先。旧集合保留用于恢复核对，不参与默认检索。历史备份和退役集合仍可能保有旧内容，工作台内的清除操作不能替代对备份的保管与清理。

迁移后备份时，先停止写入并执行完整 `stop`，核实 PostgreSQL、Redis、Milvus 和 Neo4j 都已退出，再将 `full/state` 与 `full/conf` 一并备份到受控存储。保留独立的 PostgreSQL 逻辑备份。不要复制运行中的数据库文件充当一致性备份。不要手动重放旧的排队任务，先核实方案批准记录和队列状态。

## 医学知识库与真实论文回归

Linux 原生程序检测到本地重排权重后，自动使用同机 BGE-M3、Milvus 和 bge-reranker-v2-m3。运行程序使用 CPU，批量入库需要等待。下载模型前确认约 2.3 GB 的可用空间。文件来源和 SHA-256 固定在 [knowledge_assets.json](knowledge_assets.json)。遇到公开来源修订或校验不符，准备脚本会中止并保留原文件。

~~~sh
data/.native/.venv/bin/python scripts/native/prepare_knowledge.py --reranker --papers
data/.native/.venv/bin/python scripts/native/prepare_knowledge.py --reranker --papers --verify-only
~~~

首次装入权重后，在无活动任务时执行下列命令。已配置好模型的实例可跳过重启。

~~~sh
python3 scripts/native/manage.py restart embedding
python3 scripts/native/manage.py restart api worker
python3 scripts/native/manage.py health
~~~

公开文献回归仅用于本地非商业研究验证。样本含 CC BY、CC BY-NC、CC BY-NC-ND 等不同许可，使用前查看各文献的授权条款。保留原始 JATS XML，不重发全文或附件。测试会将问题和已选的公开论文摘录发送给本机配置的模型供应商，可能产生调用费用。没有可用的评分和回答模型时，正例不能通过完整验收。常规单元测试无需联网或模型密钥。

~~~sh
data/.native/.venv/bin/python scripts/native/test_public_knowledge.py --cold
data/.native/.venv/bin/python scripts/native/test_public_knowledge.py --resume
data/.native/.venv/bin/python scripts/native/test_public_knowledge.py --retry
~~~

- 测试语料、校验清单、状态、SQLite 和结果位于仓库下的 `data/kb-medical-test/`。使用独立 Milvus 集合 medstatforge_public_trials_v4 和 Redis DB 10。测试时不要在该目录放入私有文献或其他项目数据。不要同时开启多个测试进程。
- 首次运行通过项目上传接口入库。再次运行会复用同一批实际片段，重新解析并逐个对照数据库和 Milvus 标识。cold 跳过 Redis 读缓存，resume 校验已保存的结果，retry 重跑失败项。方法比较会检查两个研究的插补参数与各自的证据引用。
- 结果在 results 下。coverage.json 记录当前版本、叶块和章节引用数。comparison.json 保留按论文拆分的参数差异。checks.json 逐题检查评分、重排、范围、回答和引用。answer-*.json 包含真实模型回答与引用片段，需人工复核。脚本的模式匹配只用于回归。
- 章节号只适用于 JATS 全文的逻辑顺序。补充材料链接保留引用关系，不自动请求外部附件。PDF 页码取物理页，双栏、跨页标题、表格、图片类型识别采用启发式解析，扫描页面择优采用 OCR。原始上传文件仍在受控存储中，应当在上传前去标识化。
- 检索接口 POST /api/projects/{project_id}/rag/query 支持 resource_ids。省略表示当前项目有效资源，显式空数组表示不使用文献，继续补充时沿用初始范围。数据库只允许有效解析版本进入召回和引用。向量写入失败时会保留文本，按指数退避重试。新建任务可在同机 API 重启后恢复，迁移前缺少 multimodal 步骤记录的旧任务须先核对文件归属和解析历史。
