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
