# 探索发现

## 项目命名

项目正式命名为 `MedStatForge`：`Med` 表示医学/临床研究，`Stat` 表示医学统计，`Forge` 表示将文献、方法和数据锻造成可执行分析，而不是停留在问答。

## 文档与目录治理（2026-08-21）

- 根目录只保留运行与文档入口 `README.md`；所有解释性 Markdown 按稳定职责归档到 `docs/`，而非与 Compose、镜像和源码混放。
- `docs/` 的分类是产品范围（`product`）、当前和目标架构（`architecture`）、Agent 设计与评测（`agent`）、用户可见功能契约（`features`）、开发过程记录（`development`）和第三方资产（`assets`）。
- 当前 API 的扁平模块已具备清晰职责，但不应仅为目录美观立即迁移。未来只有在 API 路由、应用编排、领域 Contract 和基础设施适配出现重复耦合时，才按测试保护的渐进式路径拆分。

## SuperMew

- WSL2 路径：`/home/exist/workspace/SuperMew`。
- 技术栈：FastAPI、Vue 3/Vite/TypeScript/Pinia、LangChain/LangGraph、PostgreSQL、Redis、Milvus、Docker Compose。
- 文档链路：PDF/Word/Excel/HTML 上传，三级层级分块；叶子块写入 Milvus，父块写入 PostgreSQL/Redis。
- 检索链路：Dense + BM25 + RRF、Rerank、Auto-merging、复杂度分类、子问题并行、证据评分、一次查询重写、HITL、SSE Trace。
- 已有会话、JWT/RBAC、上传任务、文档引用和检索过程可视化。
- 主要限制：文档/父块模型以 filename 为主，知识库偏全局；需要项目级租户隔离、版本化资源和更细的资源类型/章节元数据。

## medical-analysis-orchestrator

- 严格状态机：inspect → recommend → confirm → execute → report。
- 模块注册表包含 20 个已就绪的常见与扩展医学统计模块。
- 原始数据只读；清洁副本、确认清洗日志、方案 SHA-256、输入/产物哈希、运行环境和统一结果对象均可审计。
- 结果对象包含表、图、模型、诊断、警告、局限、叙述和 session metadata；图形由 R 生成。
- 适合作为独立统计执行内核，通过适配层接收冻结后的 analysis_config.yml；不应由主 Agent 直接修改配置或绕过确认。

## 产品共识

- 三个入口：数据探索；数据 + 参考资料的文献方法复现；完整自然语言 Prompt。
- 三个入口汇聚到同一个可表单编辑、可审阅、可确认的 AnalysisPlan。
- 知识库不局限于论文，支持指南、代码、量表手册、数据字典、SOP 等私有资源。
- 主 Agent 负责编排；专门 Agent/Tool 返回结构化证据或建议；统计执行由独立 Worker 完成。

## 实施验收结论

- 资源路径保持项目级私有隔离：PDF 真实论文被解析为 57 个章节块，DOCX 与 XLSX 分别生成 2 与 1 个块；MethodProfile 从块级证据生成，Milvus 稠密向量与 BM25 经 RRF 融合后返回带章节引用的 `hybrid` 检索结果。
- 医学统计内核以仓库快照复制到 Worker 的 `/opt/medical-skill`。真实 90 行模拟队列经 `inspect → recommend → 人工表单审阅 → confirm → execute` 完成；R 4.4.2 生成 55 个审计产物，统一结果对象导入描述性统计和 Logistic 回归结果。
- 运行时边界不是“本机有 R 就可运行”：Worker、API 和 Vue 构建均使用 Docker 镜像内的解释器。项目内部 Ubuntu/Node 基础镜像通过 `scripts/bootstrap-internal-images.sh` 初始化并复用，宿主机只需要 Docker Desktop/WSL 的容器引擎。

## 通用 RAG 升级基线（2026-08-12）

- SuperMew 已落地的可迁移能力：`DocumentLoader` 的 LangChain Loader 与 Unicode 清洗；L1/L2/L3 递归块和父子关系；BGE-M3 1024 维归一化向量；Milvus 服务器端 BM25 sparse vector、Hybrid Search、RRF；Auto-merging；可选 HTTP rerank；LangGraph 的复杂度规划、并行子问题、证据评分、一次 Step-back/HyDE 改写、HITL 恢复和 Trace。
- MedStatForge 的迁移原则：所有 Milvus filter 必须带 `project_id`；所有块仍关联 private resource；统计执行的 confirm gate 不允许由 RAG 路由绕过；模型和 rerank 失败必须显式 trace 降级而不能伪造结果。
- 当前 MedStatForge 数据库没有版本迁移框架。升级将采用一次性、幂等的 `init_database` schema 补列逻辑，以兼容已有 PostgreSQL named volume 与 SQLite 测试库；后续再引入 Alembic。

## BGE-M3 隔离服务验收（2026-08-12）

- BGE-M3 已作为单独的 Docker 服务运行，权重及 Python/PyTorch 运行时没有使用宿主机环境；完整模型主权重（约 2.27 GB）持久化到 Docker named volume。
- 服务接口 `/embed` 实测返回 1024 维归一化向量；API 的 `rag_embedding` 适配层经 Compose 私有网络调用成功，Trace 模式为 `bge_m3_service`。
- 国内网络的可靠路径为：阿里云 PyPI（通用包）+ ModelScope（模型元数据/小文件）+ PyTorch 官方 CPU wheel index（安全要求的 `torch 2.6.0+cpu`）。这不是运行时宿主机依赖，所有内容均在镜像或 Docker 卷中。

## 新版 RAG 全栈闭环（2026-08-13）

- `medstatforge-api:latest` 和 `medstatforge-web:latest` 已从当前项目源码构建并作为 Compose 默认服务运行；Web 仅暴露 `127.0.0.1:5173`，通过 Nginx 同源 `/api` 私网转发到 API。
- 真实验收资源在项目 `bec4e963-aeac-403e-bc8d-3dd1299fb7d4`：34 个 L3 叶块已成功写入新版 Milvus collection，查询返回 `native_hybrid`、`bge_m3_service`、1024 维向量和 8 个带层级/章节引用的结果。
- 构建后的 API 镜像内具备新版解析、分块、Milvus 与编排模块；完整测试使用只读源代码挂载来覆盖 Compose/Dockerfile 静态断言，业务依赖始终来自容器镜像。
