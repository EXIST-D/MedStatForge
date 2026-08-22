# MedStatForge：Agent + RAG 医学研究工作台首版计划归档

> 状态：**已完成的首版计划归档**。当前维护与测试约定见 [MAINTENANCE_BASELINE.md](MAINTENANCE_BASELINE.md)；本文件保留阶段决策与历史验收线索，不作为当前功能缺口清单。

## 目标

在不修改 SuperMew 与医学统计 skill 的前提下，形成 MedStatForge 的 MVP 规格：以 WSL2 + Docker 为开发/部署基线，提供私有项目知识库、主研究助手、多专门 Agent/Tool、表单化分析方案和受控医学统计执行。

## 阶段

- [completed] 阶段 1：只读探索 SuperMew 与医学统计 skill
- [completed] 阶段 2：确定产品边界、用户路径与 MVP 能力
- [completed] 阶段 3：确定技术架构、领域模型和服务边界
- [completed] 阶段 4：确定 MVP 验收标准与后续演进路线
- [completed] 阶段 4.1：补充代码仓库结构、目录职责和分层技术栈
- [completed] 阶段 5：初始化 Git、Docker 与可运行的 API/Worker 基础工程
- [completed] 阶段 6：实现并验证项目→资源解析/持久化→RAG→方案确认→真实异步运行闭环（R 4.4.2 execute 与统一结果对象导入已验收）
- [completed] 阶段 7：实现 Vue 3 工作台、Milvus 混合检索与 MethodProfile 审阅体验（生产 Vue 构建、同源代理与项目运行历史已验收）
- [completed] 阶段 8：Docker 全栈验收、运行说明和交付审计
- [completed] 阶段 9：将通用 RAG 升级为 LangChain 解析、文本清洗、L1/L2/L3 分层块及完整块元数据
- [completed] 阶段 10：接入本地 BAAI/bge-m3、Milvus 原生 BM25/Hybrid Search/RRF、候选池、Auto-merging 和可选 Rerank
- [completed] 阶段 11：接入 FAST_MODEL/GRADE_MODEL 的复杂度规划、并行子问题、证据评分、一次改写和 HITL 恢复
- [completed] 阶段 12：RAG Trace API/前端可视化、真实文献验收、容器回归、部署文档与交付审计
- [completed] 阶段 13：隔离 BGE-M3 embedding 服务激活、权重持久化及 Compose 私网 API 调用验证
- [completed] 阶段 14：重建并部署完整 API/Web 容器，使默认全栈使用新版 RAG，并完成真实入库—Hybrid 检索验收
- [completed] 阶段 15：构建会话型 LangChain/LangGraph 主研究 Agent、受控工具调用、持久记忆、SSE 与会话级 HITL
- [completed] 阶段 16：重构亮色 Vue 研究工作台、组件/Pinia Store、可追踪知识库入库任务与证据联动
- [completed] 阶段 17：归档全部项目文档、建立分类导航，并形成当前/目标目录职责与渐进式演进方案

## 当前约束

- 首版单研究者本地部署，知识资源仅用户私有上传。
- 前后端分离；参考 SuperMew 的 Vue/FastAPI/LangGraph 方向。
- RAG 是核心能力，不是统计模块的附属功能。
- 医学统计执行必须经过 inspect/recommend/confirm/execute/report 约束。
- 用户已授权进入业务代码开发；目标是跑通 MVP 基础闭环。
- 首版使用确定性嵌入与项目内 BM25/RRF；当前 Milvus 与 R 4.4.2 已完成真实容器内验证，未来可替换嵌入模型/LLM 而不改变安全确认边界。
- 2026-08-11 起，目标升级为：在 Docker 中落地 PostgreSQL 持久化、Redis Worker、真实医学 skill 调用适配、Milvus 混合检索和 Vue 3 前端；仅在运行产物已实际导入时才标注分析完成。
- 开发/运行时隔离：除 Docker Desktop 外，容器不能使用宿主机 Python、R、Node、skill 或 R library；医学 skill 固定为仓库内快照，R/Node 运行时必须来自镜像层。
- 2026-08-12 起，用户授权将 SuperMew 的通用 RAG 策略适配到 MedStatForge；复用思想与可迁移代码，但维持项目级私有隔离、医学统计执行确认门和独立代码命名。
- 外部模型凭据只能从运行时环境变量读取；严禁写入源码、镜像层、Docker Compose、Git、文档、日志或测试断言。

## 错误记录

| 错误 | 处理 |
|---|---|
| 首次读取 codebase-onboarding 使用了错误的 skill 根路径 | 改用 C:\\Users\\86176\\.codex\\skills\\codebase-onboarding |
| PowerShell 环境无 ConvertFrom-Yaml | 不依赖该命令，改用已有文本与 Python/选择性读取 |
| 初次迁移时目标 WSL 目录已存在但为空 | 验证目录为空后仅迁移规划文档 |
| Docker Hub 拉取 `python:3.12.10-slim-bookworm` 时 OAuth 请求超时 | 先用 WSL 本机 Python 取得有效 TDD RED/GREEN；镜像构建稍后重试，不重复相同网络失败路径 |
| WSL 新建 venv 安装 PyPI 依赖在 120 秒内未完成 | 不依赖在线安装；检查现有 SuperMew 项目虚拟环境作为只读测试解释器 |
| 复用解释器的首个 WSL 探测命令被 PowerShell 提前展开变量 | 改用无 shell 变量、无 here-document 的直接 Python `-c` 调用 |
| RED 检查点误纳入新建但未完整安装的 `.venv` | 立即停止追踪但保留本地文件，并补充 `.gitignore`；不重写 Git 历史以保留 TDD 检查点 |
| 运行中 API 镜像尚未包含新增的文档解析依赖 | `docker compose exec api` 缺少 `pypdf`；实现完成后强制重建 API/Worker 镜像再验证，避免把旧容器当成验证结果 |
| 全栈 `docker compose build api` 在外部依赖下载阶段持续无输出并超出 2 分钟 | 未重复盲等；已停止卡住的构建，确认 Milvus 依赖服务可独立启动。需要待 Docker/PyPI/Node 镜像网络恢复后执行最终重建与 E2E 验收。 |
| 真实 PDF 上传时 project_data named volume 对非 root API 用户不可写 | 添加一次性 `storage-init` 服务在卷挂载后设置固定应用 UID；API/Worker 保持非 root。 |
| PostgreSQL 资源/切块写入出现 FK 违反 | 在创建块前显式 flush 资源父记录；SQLite 与真实 PostgreSQL 回归均已通过。 |
| `rocker/r-ver`、Node/Nginx 镜像拉取的 Docker Hub OAuth 令牌超时 | Python API 镜像已用缓存重建；Worker 暂复用该镜像，真实 inspect/recommend 已验证。R 4.3+ execute 仍等待外部运行时镜像/包源恢复，失败状态被真实持久化。 |
| CRAN Worker 安装替代方案被 Debian 源 502 阻断 | 不降级 R 版本或伪造执行，改回不依赖下载的 Python Worker 以继续验证安全阶段。 |
| Milvus 默认 collection 的 `id` 为 int64，但初版写入 UUID 字符串 | 使用稳定 SHA-256 截断 int64 作为向量主键，并把 UUID 保留在动态 `chunk_id` 字段；真实混合检索已复验。 |
| 浏览器端旧静态产物把 API 固定为 `localhost:8000` | 改为 Nginx 同源 `/api/` 代理；为缓存中的旧产物加临时响应替换，正式 Vue 源码已默认使用相对 API 地址。 |
| 完整执行预检把建议工具 `inspect` 当作 R 执行模块 | 表单适配只选择 registry 中的 `descriptive` 与 `logistic-regression`；后续失败才会真实反映运行时依赖。 |
| Docker Hub Node/R 基础镜像拉取超时 | 不回退到宿主机 Node/R；保留内部多阶段 Web Dockerfile 与完整 `Dockerfile.r`，待镜像网络恢复后执行最后的容器化构建验收。 |
| 2026-08-12 构建 `embedding` 镜像时 PyTorch/sentence-transformers 下载在 64 秒无输出超时 | 已尝试 Compose BuildKit 与 legacy docker build 两种路径；不重复盲等并不将 BGE 服务标记为已启动。服务、缓存卷、API 调用与单元测试已完成，待镜像源稳定后以 `docker compose build embedding && docker compose up -d embedding api` 激活。 |
| 国内 PyPI 镜像没有可安装的 `torch==2.6.0+cpu` wheel | 通用依赖仍使用阿里云 PyPI；CPU-only PyTorch 改由官方 CPU wheel index 下载，以满足 Transformers 对 `pytorch_model.bin` 的安全版本要求。 |
| 手工升级 PyTorch 后的本地镜像保留了临时 `pip install && tail` Cmd | 在 Compose 为 `embedding` 固定 `command: ["python", "entrypoint.py"]`，并以单元测试防回归；服务已健康启动。 |
| 重建完整 API 镜像时 BuildKit 长时间无层级输出 | 已停止本次孤立构建，不影响已验证的 embedding 容器。用挂载当前 API 源码的隔离容器完成私网调用验证；后续网络稳定时重建 API 即可把同一已验证适配层固化进镜像。 |
| 初次运行 Markdown 链接校验时将 Python 循环压缩为单行，随后 orchestration 层不可用 `Buffer` | 改用 PowerShell 编码的多行只读 Python 脚本；全部本地 Markdown 链接已验证通过。 |
