# MedStatForge 可持续维护基线

更新：2026-08-22。本文记录当前可运行工作台的维护边界，而非下一阶段功能规划。

## 当前状态

MedStatForge 已具备单研究者本地部署下的完整研究闭环：项目私有知识库与数据盘点、RAG/Agent 编排、人工审阅与确认、Redis Worker 医学统计执行、可审计结果解释和安全交付。它不是演示用前端或单一统计案例；症状网络分析仅是已通过的真实回归样例之一。

| 层 | 当前职责 | 维护入口 |
| --- | --- | --- |
| Web | Vue 3、Pinia、SSE、审阅与交付界面 | `apps/web/src/` |
| API | 项目隔离、Agent/RAG、状态、制品、审阅门 | `services/api/app/` |
| RAG | 解析/OCR、三级块、BGE-M3、Milvus Hybrid、断言与 Trace | `document_parser.py`、`rag_*`、`milvus_store.py` |
| Worker | Redis 消费、确认复核、R 统计执行、结果导入 | `services/api/app/worker.py`、`services/worker/` |
| Tooling | 固定版本的医学统计模块与结果对象约定 | `integrations/medical-analysis-skill/` |
| 持久化 | Alembic、PostgreSQL、Artifact Version、LangGraph checkpoint | `services/api/migrations/`、`database.py` |

当前真实目录和技术栈以 [CURRENT_PROJECT_DIRECTORY.md](../architecture/CURRENT_PROJECT_DIRECTORY.md) 为准；产品边界以根目录 [README.md](../../README.md) 为准。

## 文件生命周期

### 应提交的源文件

- API、Worker、Web、医学统计 Skill、Alembic migration、Compose/Dockerfile、测试与可读文档。
- `docs/features/`：已实现、用户可见的行为与安全边界。
- `docs/architecture/`：当前事实，或明确标识为未来目标的结构提议。
- `docs/development/`：实施记录、维护基线和已完成/待办计划。

### 仅可再生、不得提交的本地内容

| 路径模式 | 来源 | 清理规则 |
| --- | --- | --- |
| `apps/web/node_modules/`、`apps/web/dist/`、`*.tsbuildinfo` | 前端本地构建 | 可随时删除；Docker 构建会重新生成 |
| `__pycache__/`、`.pytest_cache/`、`.coverage`、`htmlcov/` | Python/R 测试 | 可随时删除 |
| `.r-library/`、`.venv/` | 宿主机遗留依赖 | 不作为运行依赖；可随时删除 |
| `.env` | 本机模型/部署配置 | 永不提交；仅保留 `.env.example` |

Docker named volumes（项目原始文件、PostgreSQL、Milvus、Embedding 模型）**不属于仓库清理对象**。它们含有用户私有数据或昂贵模型缓存，必须通过明确的备份/删除流程单独处理。

## 文档状态约定

- “当前”文档描述已实际部署并已验证的行为。
- `MVP_SPEC.md`、`TASK_PLAN.md` 是完成首版时的历史基线，不能再被当作当前能力清单。
- `GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md` 是已实施方案的设计归档；对应落地记录见 `GENERIC_RESEARCH_PIPELINE_IMPLEMENTATION.md`。
- `TARGET_REPOSITORY_ARCHITECTURE.md` 是后续路由/模块拆分的提议，不意味着相应目录已经存在。

## 每次迭代的最低检查

1. 先增加或调整紧贴改动的测试，再修改生产逻辑。
2. API 使用隔离 SQLite 运行完整测试；不要让真实项目数据库污染断言。
3. 涉及 Worker/R 图形或报告时，在 Worker 镜像内运行对应专项测试。
4. 涉及 Web 时，运行 Vitest 与 `vue-tsc -b && vite build`；生产页面仅从 Docker 构建产物提供。
5. 检查 `git diff --check`、未跟踪文件和文档链接；不提交 `.env`、构建输出、患者级数据或运行产物。
6. 数据库修改只新增 Alembic 迁移；不得恢复应用层 `create_all()`。

## 2026-08-22 清理结论

- 已确认所有 Vue 组件、Pinia Store 和统计 Skill 模块具有实际导入/调用边界，没有删除业务代码。
- 已移除新版审阅 Dock、折叠式引用来源与当前侧栏替代后的旧 CSS 片段，并以 `stylesGovernance.spec.ts` 防止其回流。
- 已清理 WSL 工作树中被 `.gitignore` 排除的前端构建缓存、Python/R 缓存和宿主机依赖；Docker 运行栈及 named volumes 不受影响。
