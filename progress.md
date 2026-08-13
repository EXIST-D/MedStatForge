# 工作进度

## 2026-08-10

- 项目正式命名为 `MedStatForge`（Med + Stat + Forge）：将文献、方法和数据锻造成可执行分析。
- 完成 SuperMew 与 medical-analysis-orchestrator 的只读探索。
- 与用户确认：首版单研究者本地部署、私有知识库、通用医学统计场景、前后端分离、主 Agent + 专门 Agent/Tool、表单化方案编辑与审阅。
- 当前开始整理 MVP 规格；尚未修改任何业务代码或两个源项目。
- 形成 `MVP_SPEC.md`：明确 Agent+RAG 双引擎、三种入口、知识资源类型、MethodProfile、表单化方案、Worker 隔离、WSL2+Docker 基线、MVP 范围与验收标准。
- 形成 `task_plan.md`、`findings.md`、`progress.md` 作为后续持续迭代的规划记忆；未修改 SuperMew 或医学 skill。
- 新增 `PROJECT_STRUCTURE.md`：给出前端、API、编排、RAG 核心、Worker、医学 skill 适配器、基础设施、测试和 Docker Compose 的带注释代码框架与技术栈。

## 2026-08-11

- 开始实现阶段：规划文档已迁移到 WSL `/home/exist/workspace/MedStatForge`，Git 已在 `main` 分支初始化。
- Docker 已拉起 PostgreSQL 与 Redis；首次 API 镜像构建受 Docker Hub OAuth 网络超时影响，改用本机 Python 先完成 TDD 验证。
- 新建 venv 的 PyPI 安装同样超时，下一步复用现有 SuperMew 虚拟环境进行只读测试验证。
- 已完成 RED→GREEN：`services/api/tests/test_api.py` 覆盖项目创建、私有文本资源、检索、方案确认与受控运行创建；Docker 容器内与 WSL 测试解释器均通过。
- Docker Compose 已启动 API、Worker、PostgreSQL 和 Redis；`http://127.0.0.1:8000/health` 返回健康状态。
- 新增隐私安全 CSV 盘点端点：仅输出行列数、变量名与缺失汇总，不返回患者级数据；3 条 API 工作流测试均通过，并已在 Docker 重建后验证健康检查。
- 新增真实知识资源上传：文本、Markdown、CSV、R/Python 文件会保存在 Docker 项目卷的 `projects/<project_id>/resources/` 下，并进入项目范围内检索；4 条 API 测试通过。
- 开始全量开发阶段：确认现有运行中容器为旧镜像，缺少 `pypdf` 等新依赖；后续验收将使用重建后的镜像，避免误报验证状态。
- 已用 SQLAlchemy 建立 PostgreSQL/SQLite 兼容的持久化模型：项目、资源、章节块、MethodProfile、数据集、方案与运行状态均已脱离进程内内存。
- 已实现 PDF/DOCX/XLSX 文本提取和章节化块；资源原文件以项目路径写入 named volume，块级引用用于 MethodProfile 和检索返回。
- 已接入 Redis 队列、Worker 状态回写、医学 skill 子进程适配（inspect/recommend/confirm/execute）；未确认方案仍会被 skill 拒绝。
- 已加入 Milvus 稠密检索、项目内 BM25 及 RRF 融合；服务未就绪或依赖不存在时返回 `lexical_fallback`，不伪造混合检索。
- 已加入 Vue 3 工作台和 R 4.4 Worker Dockerfile；Milvus/etcd/MinIO 已在 Compose 内启动并且 Milvus Proxy 就绪。
- API 回归测试在独立 SQLite 临时库通过：7 tests OK。完整 Docker API/Worker/Web 重建正在受外部 Python/Node 镜像依赖下载阻塞，旧运行容器不作为本次实现的验收依据。
- 已增加主研究助手的受控路由：检索、盘点和建议可由自然语言触发；任何“直接执行”请求都会路由到方案审阅，不能绕过确认。当前 API 回归为 8 tests OK。
- 真实 Docker API 验证：成功上传医学论文 PDF，提取 57 个章节块、生成 11 条 MethodProfile 证据，并以 `hybrid` 模式获得 9 个检索命中；DOCX 和 XLSX 也分别成功生成 2 与 1 个章节块。
- 真实 Redis Worker 验证：合成队列任务完成 `inspect → recommend`，持久化 8 个产物；重新推荐后确认运行时 Python/R 自动装包均为 `false`。
- 真实 confirm 验证：人工补齐合成数据的描述性分析方案后，skill 的 `confirm_plan.py` 返回 confirmed。真实 execute 到达 R 环境检测后安全失败（当前 Worker 未含 R 4.3+）；失败运行和已产生的审计产物已持久化，未导入或伪造统计结果。
- 隔离改造：medical-analysis skill 已作为项目内 `integrations/medical-analysis-skill` 快照复制进 Worker 镜像；容器内确认存在 `/opt/medical-skill` 且没有宿主机 skill 挂载。剔除了 Windows `.r-library` DLL，避免误把宿主二进制作为 Linux 依赖。
- 容器内 API 回归已升级为 10 tests OK；验证镜像内含 `/opt/medical-skill`，且没有宿主机 skill 挂载。
- 修复真实 Milvus 主键不兼容：保留业务 UUID 为 `chunk_id`，以确定性 signed-int64 作为 Milvus 主键；通过 Web 同源代理实测 `hybrid` 检索返回章节证据。
- Web 端改为仅暴露 `127.0.0.1:5173`；Nginx 通过 Compose 私有网络转发 `/api/` 至 API，API 的 `8000` 不再暴露给宿主机。浏览器验收已确认项目列表可经同源代理加载。
- 真实隔离链路再次验证：`recommend` 完成并持久化 8 个产物；表单映射后的 Skill 配置可以经 API 内置 skill 快照确认。一次执行预检还发现并修正了错误地将 `inspect` 放入可执行 R 模块列表的问题。
- 新增 `services/worker/Dockerfile.r`：R 4.4、Python、医学 skill 和核心 R 包均在镜像构建期安装，运行时不使用宿主机环境。完整镜像已实际构建并确认 `/opt/R/4.4.2/bin/Rscript`、`ragg` 与 `/opt/medical-skill` 可用。
- 全链路真实执行验收：90 行模拟队列数据通过已人工审阅/确认的 `descriptive + logistic-regression` 方案，Redis Worker 完成 R 4.4.2 执行；运行 `eda38995-bd6f-4932-935f-e1aca462fea8` 导入 `descriptive` 与 `logistic-regression` 结果并登记 55 个可审计产物（含 DOCX 报告和图形 QA）。
- 默认 Compose Worker 已切换为完整 `Dockerfile.r`。新增 `scripts/bootstrap-internal-images.sh`：首次构建项目内部 Canonical Ubuntu 与 Node 基础镜像，已存在则复用；业务运行不调用 WSL/宿主机的 Node、Python、R、skill 或 R library。
- API 增加项目级运行历史端点；容器内 API 回归升级到 11 tests OK。Vue 工作台重开项目时会读取持久化的运行、已导入结果和产物数量，成功执行不再把 skill 原始日志作为主提示。
- Docker 构建器在一次“强制刷新基础镜像”后对重复 Worker 构建出现无输出等待；已停止仅由本次命令产生的孤立 BuildKit 进程，现有已验证运行栈未受影响。Bootstrap 脚本已改为复用存在的内部镜像，避免日常开发触发该网络等待。

## 2026-08-12

- 用户授权进行 SuperMew 等级的通用 RAG 升级：LangChain 解析/清洗/三级分块、BGE-M3、Milvus 原生稀疏检索与混合召回、Auto-merging、Rerank、模型驱动的纠错 RAG、HITL、Trace。
- 已完成两边实际代码审计：MedStatForge 当前为固定 1200 字符块、128 维哈希向量、Python BM25 与规则 MethodProfile；SuperMew 已实现上述完整通用策略。将以独立适配层迁移，避免直接耦合 SuperMew 的用户/会话模型。
- 已启用文件化计划、TDD 和 Docker 隔离规范。用户提供的 DeepSeek 凭据将仅在需要真实模型验收时通过运行时环境变量注入，绝不持久化。
- 已完成通用 RAG 代码升级：PDF/DOCX/XLSX/HTML 的 LangChain Loader 优先解析与后备解析、Unicode NFC/控制字符/零宽/BOM/PUA/孤立 surrogate 清洗、L1(2400/400)→L2(1200/200)→L3(800/100) 递归块，以及文件/类型/页码/层级/父根/索引元数据。
- 已完成版本化 Milvus collection：1024 维向量、中文 analyzer、服务端 BM25 sparse 向量、Dense+Sparse 原生 Hybrid Search、RRF、L3 召回候选池 30、两级 Auto-merging、可选 HTTP Rerank 及显式降级 Trace；真实 Milvus 插入后 Hybrid Search 已返回带页码的命中。
- 已实现 `knowledge/reprocess` 与 `knowledge/reindex`：前者保留用户原始私有文件、仅重建派生分层块；后者只索引 L3。容器内 API 回归扩展至 22 项全部通过。
- 已实现 FAST_MODEL/GRADE_MODEL 的复杂度判断、2–4 子问题并行召回、一次 Step-back/HyDE 改写、结构化证据评分和 HITL 恢复。使用用户提供的凭据做了一次临时容器调用，DeepSeek Flash 返回 JSON 成功；凭据未写入磁盘、日志或 Git。
- 前端右侧知识检索面板已显示 RAG Trace（召回、层级合并、rerank、模型、置信度、耗时）与澄清/范围选择后的恢复输入。
- 新增独立 `embedding` Docker 服务，设计为专有 bge-m3/PyTorch 镜像与 Docker named cache。两种构建路径均在外部依赖下载阶段 64 秒无输出超时；未将该服务假报为运行成功。API 在此期间安全以哈希向量回退，Trace 显式记录该状态。

- 最终验收：Vue 工作台镜像重新构建并重启成功；独立容器 API 全量回归为 23 tests OK；真实 Milvus native Hybrid 检索验证已在 Compose 私有网络完成，返回 2 个命中并保留页码。当前 Git 工作区干净。

## 2026-08-12：独立 Embedding 激活

- 诊断确认：Docker 容器访问清华 PyPI 会 TLS EOF；阿里云 PyPI 可稳定下载通用依赖，ModelScope 可提供 BGE-M3 的配置/分词器。`torch==2.6.0+cpu` 在国内 PyPI 中不可用，因 Transformers 安全加载 `.bin` 权重要求 PyTorch 2.6+，最终通过 PyTorch CPU wheel 源安装。
- 已实际构建并验证隔离依赖层：`torch 2.6.0+cpu`、`sentence-transformers 3.4.1`。正式 `medstatforge-embedding:latest` 只依赖 Docker 镜像层与 Docker named volume，没有宿主机解释器、包或模型挂载。
- 模型提供方使用 ModelScope `BAAI/bge-m3@master`，仅缓存 SentenceTransformers 必需配置、tokenizer 与 `pytorch_model.bin`，跳过 ONNX/图片资产。`pytorch_model.bin`（2,271,145,830 bytes）已完整持久化于 `medstatforge_embedding_model_cache:/models`。
- 已发现并修复手工升级镜像遗留临时 Cmd 的问题：Compose 现固定执行 `python entrypoint.py`。`embedding` 健康检查已通过；真实 `/embed` 返回 `BAAI/bge-m3` 的 1024 维单位范数向量，首次推理约 26 秒。
- 已用独立 API 容器（只挂载项目源码，不挂载任何宿主 Python 环境）经 `medstatforge_default` 私网调用 embedding 服务；`app.rag_embedding.embed` 返回 `bge_m3_service` 和 1024 维单位向量。完整 API 镜像重建仍受 BuildKit 无输出等待影响，已停止该孤立构建；不影响已启动且已验证的 embedding 服务。

## 2026-08-13：新版 RAG 全栈部署

- 用户要求完成完整 API/Web 容器重建与新版 RAG 默认链路闭环。已确认 `medstatforge-api:latest` 已于本轮开始前构建完成，镜像内包含 1024 维 BGE、L1/L2/L3 和 `medstatforge_chunks_v2` 新 collection。
- 直接运行镜像内完整单测时，5 个 Dockerfile/Compose 静态检查因测试设计需要 `/repo` 源码目录而失败；这不是 API 业务回归。后续回归将以只读项目源码挂载的隔离测试容器运行，避免将测试路径问题误判为镜像问题。
- 已以 `--no-build --force-recreate` 启动 PostgreSQL、Redis、etcd、MinIO、Milvus、embedding、API 和 Web；API 镜像 digest 为 `sha256:fd83fa0d…`，内部确认具有 1024 维、L1/L2/L3 与 `medstatforge_chunks_v2` 实现。
- 完整 API 回归在隔离测试容器中通过（28 tests OK）；测试只读挂载仓库以满足 Compose/Dockerfile 静态检查，不使用宿主机解释器或依赖。
- 已用 `http://127.0.0.1:5173` 的同源 `/api` 完成真实闭环：创建项目 `bec4e963…`、入库统计方法资源、索引 34 个 L3 叶块（0 failures）、查询获得 8 条结果；Trace 为 `native_hybrid`、`bge_m3_service`、1024 维、candidate_k=30、leaf_retrieve_level=3，耗时 311ms。
- Web 镜像已从当前 Vue 源码重新构建并强制重建容器；浏览器入口 `http://127.0.0.1:5173` 返回 200，容器内 Web→API 私网健康检查成功。新版 RAG 现为默认全栈路径。

## 2026-08-13：会话型主 Agent 升级

- 用户授权升级 Agent 通用策略：LangChain `create_agent` 主对话、模型驱动工具选择、会话记忆、SSE、统一 LangGraph 编排、会话级 HITL 与专业 Agent 合约。
- 已对照 SuperMew 运行时确认其基线为 LangChain 1.2.13、LangGraph 1.1.3、LangChain OpenAI 1.1.11；MedStatForge 当前 API 镜像没有 LangGraph/OpenAI adapter，升级会将这些依赖显式纳入隔离 API 镜像。
- 安全决策：LLM 工具集合只能读取私有证据、读取聚合数据盘点、生成 MethodProfile、创建草案和解释已导入结果。`confirm` 与 `execute` 不注册为 Agent 工具，仍由表单化人工确认与 Redis Worker 控制。
- 已实现并单测：`research_sessions` / `research_messages` 持久表、自动会话标题、有限历史与研究笔记、会话级 pending HITL；主 `StateGraph` 的 `prepare_context → agent_turn → finalize` 节点统一承载每轮对话。
- Agent 启用时由 LangChain `create_agent` 注册五个受限工具：私有知识检索、聚合数据盘点、MethodProfile、方案草案、已导入结果解释；工具返回固定 `status/summary/next_actions/artifacts` 合约，单轮默认最多三次调用。确认与执行严格不在工具集内。
- 通用 RAG 已重构为 LangGraph：`classify_complexity → parallel_sub_agents(最多4) → evidence_grade → rewrite_once(最多1次) → finalize`；现有 RAG Trace 字段保持兼容。
- SSE 端点现按主图节点生成 `agent_step`、`tool_call`、`trace`、`hitl_request`、`content`、`[DONE]` 事件，并在完成后持久化助手消息与 pending state；Vue 工作台已接入会话加载、消息恢复、SSE 实时过程和会话级 HITL。
- 已在新隔离 API 镜像中验证兼容锁定组合：`langchain 1.2.13`、`langchain-core 1.2.20`、`langgraph 1.1.3`、`langgraph-checkpoint 4.0.1`、`langgraph-prebuilt 1.0.8`，`create_agent` 与两张 LangGraph 图均能加载；完整 34 项 API/RAG 回归通过。Vue 生产构建通过。
- 本轮 API 镜像重建由于依赖层完整重装耗时约 7 分钟，已改为后台导出；待导出完成后强制重建 API/Web 容器，并用同源 SSE 路径做最终验收。
- 最终容器验收完成：新 API/Web 镜像已标记为 Compose 默认 `latest` 并强制重建；Compose 中 API、Web、embedding、PostgreSQL、Redis、Milvus 全部运行。隔离 API 容器回归 34 tests OK，Vue 生产构建 OK。
- 同源真实会话验收完成：`http://127.0.0.1:5173/api/.../chat/stream` 返回 200，包含 `agent_step`、`tool_call`、`token`、`trace`、`[DONE]`；检索实际走 `bge_m3_service`、1024 维、Milvus native hybrid。未注入或持久化外部模型密钥，因而此验收使用确定性安全回退；配置运行时密钥后同一图将启用 `create_agent`。

## 2026-08-13：前端工作台重构

- 用户授权将当前单页 MVP 重构为可维护的 Chat、知识库、Sidebar、History、Trace 组件与 Pinia Store；默认主题从暗色切换为亮色临床研究档案风格。
- 重构同时升级后端为真实知识入库任务：前端将展示上传、旧版本处理、解析/三级分块、父级块入库、BGE-M3 + Milvus Hybrid 索引的实际阶段，而不是以模拟进度代替。
- 阶段 16 已完成：Vue 单体 `App.vue` 已收敛为编排壳，前端按 Sidebar、Chat、知识库、数据、方案、运行记录、RAG Trace 拆分；Pinia 分为 workspace / researchChat / knowledge 状态域。默认亮色主题使用可读的中文系统字体栈，保留可选深色切换。
- 知识库上传改为持久化入库任务：上传请求快速返回，后台线程在真实文件保存、旧版本策略、解析与 L1/L2/L3 分块、父子块和 MethodProfile 持久化、BGE-M3 + Milvus Hybrid 索引边界依次更新进度。资源列表展示页数、层级块数、Hybrid 索引状态，并可展开查看 L3 块。
- 对话升级为统一消息骨架：研究者消息右对齐，助手消息左对齐且带身份栏、SSE 工具/检索过程、持久化来源元数据与可跳转知识资源引用；右侧 RAG 面板显示检索策略、候选池、层级、重排、模型、置信度、耗时与当前来源。
- 验证：Docker 内 Vue 生产构建通过；知识入库异步 API 测试通过；Web 同源 `/api/projects` 代理可用。API 依赖层完整重建仍会在 Docker BuildKit 产生无输出等待，因此新增 `services/api/Dockerfile.runtime`，以已验证内部 API 镜像为基础只覆盖应用代码，并已用于重建运行中 API；不挂载或调用宿主机运行时。

## 2026-08-13：SuperMew 前端基线复刻

- 根据用户人工检查反馈，重新逐文件审计 SuperMew 前端：侧栏、历史会话抽屉、聊天区、消息/思考/检索详情、右侧知识脉络、知识库统计/文档表/快速入库/进度折叠和文档行状态均已纳入 MedStatForge 前端基线。
- MedStatForge 现在以 SuperMew 同类玻璃拟态 shell、侧栏与聊天布局作为界面骨架，保留默认亮色；产品名称、医学统计页面、项目隔离与私有数据语义保持 MedStatForge 自身实现。
- 知识库页已改为 SuperMew 的“统计卡片 + 文档表 + 快速入库”版式。上传文件后可见选择态、阶段数量、可折叠阶段列表、每步进度条和解析/三级分块/混合索引说明；文档表显示文件、片段数量和可检索状态。
- 修正原实时状态缺口：知识入库后台作业不再把所有阶段置于同一事务；上传、旧版本策略、解析、父级块入库、向量/Hybrid 索引均在各自提交后更新持久任务。实际轮询验证已观察到 `cleanup running → parent_store completed / hybrid_index running → completed` 状态变化。
- 验证：SuperMew 基线页面 Docker 生产构建通过；隔离 API 12 tests OK；Web 容器已重建，入口继续为 `http://127.0.0.1:5173`。
