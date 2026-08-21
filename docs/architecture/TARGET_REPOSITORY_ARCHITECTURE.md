# MedStatForge 目标仓库架构与职责

> 状态：**架构存档与渐进式演进方案**。本文区分当前已实现目录和未来建议，不代表一次性重构任务。

## 1. 本轮已落地的文档信息架构

```text
MedStatForge/
├─ README.md                         # 唯一根目录说明、启动与文档入口
├─ docs/
│  ├─ README.md                       # 文档目录与维护约定
│  ├─ product/                        # 产品范围和验收
│  ├─ architecture/                   # 当前事实、目标态、运行边界
│  ├─ agent/                          # Agent、方法复现、评测、审阅体验
│  ├─ features/                       # 可运行功能的输入/输出/安全契约
│  ├─ development/                    # 计划、发现、进度
│  └─ assets/                         # 第三方素材与许可
├─ apps/                              # 浏览器应用
├─ services/                          # API、Worker、Embedding 服务
├─ integrations/                      # 固定版本的医学统计 skill 快照
├─ docker/                            # 项目内部基础镜像定义
├─ scripts/                           # 可重复的维护脚本
└─ compose.yaml                       # 本地全栈编排
```

这一步只移动说明文档；没有改变 Docker build context、Python import、Vue alias、数据库迁移或运行时卷路径。

## 2. 当前运行目录与职责

| 路径 | 当前职责 | 不应承担的职责 |
|---|---|---|
| `apps/web/` | Vue 3 工作台、Pinia 状态、同源 Nginx 代理 | 医学统计执行、患者级数据处理、业务规则真源 |
| `services/api/app/` | FastAPI HTTP/SSE、Agent/RAG 编排、Contract、持久化编排与安全门 | R 执行、任意客户端 YAML 执行 |
| `services/api/migrations/` | 仅追加的 Alembic schema 演进 | 运行时业务逻辑 |
| `services/worker/` | Docker 化的 Redis 消费者与 R 执行镜像 | 浏览器/API 路由 |
| `services/embedding/` | 私有 BGE-M3 推理 HTTP 服务 | 项目、会话或统计业务状态 |
| `integrations/medical-analysis-skill/` | 受版本控制的统计 skill 快照、模块 registry、R 模板与契约 | 面向浏览器的 UI 或 Agent 的直接执行权限 |
| `docker/` | 可复用的内部基础镜像 | 应用业务代码 |
| `scripts/` | 显式维护操作 | 生产请求处理 |
| `docs/` | 可审阅的产品/工程知识 | 密钥、患者行、文献正文、生成产物 |

### 当前请求流

```text
Vue feature/component
  -> FastAPI main.py 路由和 Pydantic 输入
  -> 专用编排模块（Agent / RAG / Plan / State）
  -> PostgreSQL / Milvus / Redis / private volume
  -> confirmed plan only -> Redis Worker -> medical-analysis-skill
```

现有 `main.py` 是兼容历史 API 的集中入口；`contracts/`、`specialist_agents/`、RAG、状态、版本和统计适配器已经是逻辑边界。它并非“无架构”，但随着端点继续增加，路由与应用编排将成为下一个合理拆分点。

## 3. 推荐的目标代码布局（尚未移动）

仅在对应层出现重复依赖、端点继续增长且已有回归覆盖时，逐步演进为：

```text
services/api/app/
├─ api/                              # FastAPI routers、请求/响应 DTO、依赖注入
│  ├─ projects.py                    # 项目、资源、数据集
│  ├─ knowledge.py                   # 上传、索引、RAG
│  ├─ research.py                    # 会话、工作流、HITL、SSE
│  ├─ plans.py                       # 动态统计表单、校验、确认、运行
│  └─ outputs.py                     # 结果解释、EvidenceMap、科研写作
├─ application/                      # 用例编排；不直接暴露 HTTP 细节
│  ├─ research_workflow_service.py
│  ├─ knowledge_service.py
│  ├─ analysis_plan_service.py
│  └─ artifact_service.py
├─ domain/                           # Pydantic Contract、领域规则、纯校验
│  ├─ contracts/
│  ├─ plan_validation.py
│  └─ policy.py
├─ infrastructure/                   # PostgreSQL、Milvus、Redis、文件、模型适配器
│  ├─ persistence/
│  ├─ retrieval/
│  ├─ queue/
│  └─ model_clients/
├─ runtime/                          # FastAPI app factory、startup、worker entry
└─ tests/
   ├─ unit/                          # 纯规则、Contract、转换
   ├─ integration/                   # API + SQLite/Postgres/Milvus/Redis 边界
   └─ e2e/                           # Compose HTTP/SSE 用户关键路径

apps/web/src/
├─ features/                         # chat、knowledge、data、plans、runs、research-review
│  └─ <feature>/components|store|api|types
├─ shared/                           # AppIcon、Markdown、通用 API client、基础样式
├─ app/                              # 根壳、路由/工作台布局、全局 Pinia 装配
└─ tests/                            # feature 单元与浏览器 E2E 入口

integrations/medical-analysis-skill/
├─ modules/                          # module.yml 与 registry（能力真源）
├─ templates/                        # 冻结的分析配置模板
├─ references/                       # 医学统计规则与输出契约
├─ scripts/                          # inspect/recommend/confirm/execute/report
└─ tests/                            # skill 自身可重复验证
```

## 4. 迁移原则与门槛

| 阶段 | 允许的变化 | 必须满足的门槛 |
|---|---|---|
| A：文档治理（已完成） | Markdown 分类、索引、链接修复 | `rg` 无旧路径、根目录仅 README |
| B：API 路由拆分 | 先从 `main.py` 提取一个无状态 router | OpenAPI 路径不变、API 全量回归通过 |
| C：应用服务提取 | 一个完整用例迁至 `application/` | Contract/hash/确认门行为不变、端到端回归通过 |
| D：基础设施适配 | DB/Milvus/Redis 访问经窄接口封装 | 无患者行进入 Agent/checkpoint、集成测试通过 |
| E：前端 feature 化 | 一次迁移一个现有工作台域 | TypeScript 构建、Vitest、关键浏览器流通过 |
| F：测试分层 | 先移动测试，不改变断言含义 | 容器回归、SSE 顺序、Worker 哈希门均通过 |

### 不应做的事

- 不以“目录好看”为由同时搬迁 API、Worker、RAG 和统计 skill；这会打断 import、Docker COPY、Alembic 与审计链路。
- 不在拆分中改变 `inspect -> recommend -> validate -> human confirm -> Redis Worker -> skill` 安全流程。
- 不把 `confirm` 或 `execute` 暴露给主 Agent，也不把原始文献块、患者级行或密钥放进共享 Contract。
- 不将生成的 `dist`、`node_modules`、模型权重、Docker volume 内容或本地 `.env` 纳入仓库结构档案。

## 5. 下一步建议

1. 维持本轮文档分类，并在 CI 中增加 Markdown 相对链接检查。
2. 当 `main.py` 再增加一组相互关联端点时，优先拆出 `api/plans.py` 与 `application/analysis_plan_service.py`；它拥有明确的输入、输出和当前回归基线。
3. 前端后续新页面直接采用 `features/<domain>/`；旧组件仅在该域有实际变更时迁移，避免无价值搬家。
4. 为每个跨服务 Contract 写一个 schema/version test，再考虑共享 `packages/contracts`；在此之前不引入虚假的 monorepo 包层。
