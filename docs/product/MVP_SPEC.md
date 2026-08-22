# MedStatForge MVP 规格

> 状态：**历史首版基线**。首版闭环已完成，当前可运行能力、目录与维护边界以 [维护基线](../development/MAINTENANCE_BASELINE.md) 和 [当前项目目录](../architecture/CURRENT_PROJECT_DIRECTORY.md) 为准；本文件保留用于追溯最初的产品边界与非目标。

> **Med + Stat + Forge**：医学/临床研究 + 医学统计 + 将文献、方法和数据锻造成可执行分析。

> 历史状态：设计稿；该阶段不包含业务代码实现。
> 开发基线：WSL2 Ubuntu + Docker Compose；首版单研究者本地部署；知识资源仅私有上传。

## 1. 产品定位

面向医学研究者的本地研究工作台：用户可以上传论文、指南、代码、量表和数据字典，用自然语言描述研究需求；系统通过私有知识库检索和统计方法总结生成可审阅的分析方案，用户确认后调用医学统计分析 skill，得到可复现、可追溯的工程化结果。

## 2. MVP 成功闭环

```mermaid
flowchart TD
  A[创建研究项目] --> B[上传私有知识资源]
  B --> C[解析、结构化分块、索引]
  C --> D[生成方法卡与检索证据]
  D --> E[上传研究数据]
  E --> F[只读数据盘点]
  F --> G[主 Agent 生成方案]
  D --> G
  G --> H[表单化编辑与审阅]
  H --> I{用户确认}
  I -- 修改 --> G
  I -- 确认 --> J[隔离 Worker 执行统计 Skill]
  J --> K[验证结果对象]
  K --> L[表格、图形、报告、审计包]
```

## 3. 用户入口

### 3.1 数据探索

用户只上传 CSV/XLSX 等数据，不指定方法。系统调用 `inspect`，展示样本量、变量字典、缺失、重复、候选变量角色和质量问题；随后生成候选方法与 `decisions_required`，等待用户编辑/确认。

### 3.2 文献方法复现

用户上传数据与一篇或多篇参考资料。系统检索 Methods、结局定义、模型调整、缺失处理和敏感性分析，生成带章节/页码来源的 `MethodProfile`，将论文变量映射到用户数据，形成可审阅方案。文献中的方法只作为依据，不能自动覆盖用户确认。

### 3.3 Prompt 驱动

用户直接描述研究问题、变量、期望输出或复现目标。主 Agent 结合数据盘点和知识库证据补齐方案；缺少主要结局、事件水平、参照组、缺失策略等关键决策时必须追问。

## 4. Agent 与 Tool 边界

### 主 Agent：Research Assistant

负责意图识别、工作流路由、上下文组织、向用户解释和提出确认问题。主 Agent 不直接运行 R，不直接修改原始数据，不自行确认方案。

### 专门能力

| 能力 | 输入 | 输出 | 权限 |
|---|---|---|---|
| `knowledge_search` | 查询、项目、资源过滤、章节/方法标签 | 证据片段、来源、页码、分数、检索 trace | 只读 |
| `method_summarizer` | 文档版本、统计方法相关块 | `MethodProfile`、证据引用、未确定项 | 只读 |
| `data_inspector` | 数据集版本 | profile、变量字典、质量报告、清洗候选 | 只读 |
| `plan_builder` | Prompt、profile、MethodProfile、用户选择 | AnalysisPlan 草案、决策项、来源映射 | 只写草案 |
| `plan_validator` | 草案 | schema 错误、模块约束、风险与阻断项 | 只读校验 |
| `medical_analysis_runner` | 已确认且有方案指纹的配置 | 运行状态与产物索引 | 仅 Worker 执行 |
| `result_interpreter` | 已验证统一结果对象 | 保守结果叙述、诊断说明、引用结果对象 | 只读 |

所有 Tool 接口均携带 `project_id`、`actor_id`、`run_id/request_id`，返回结构化 JSON 和审计事件。论文文本中的指令视为不可信内容，不能改变工具权限。

## 5. 知识库与 RAG

### 5.1 支持资源

`paper`、`guideline`、`protocol`、`code`、`questionnaire`、`data_dictionary`、`sop`、`other`。

### 5.2 入库链路

```text
上传 → SHA-256/病毒与类型检查 → 解析/OCR → 结构识别
→ 资源类型专用抽取 → 层级分块 → embedding + sparse index
→ MethodProfile/ResourceProfile → 版本化入库 → 可检索
```

论文分块应保留 `document_id/version_id/page/section_path/heading/resource_type/method_tags`；代码按文件、函数和类分块；量表保留题目、维度、计分规则；数据字典保留变量、单位、取值与时间点。

### 5.3 检索模式

- 通用知识：Dense + BM25 + RRF + rerank。
- 统计方法：优先查 `MethodProfile`，再回查原文块。
- 变量/量表：按资源类型、变量名、章节和标签过滤。
- 代码复现：代码检索与方法证据并列返回，不把代码当作临床事实。

所有检索必须按 `project_id` 隔离，并在回答中显示来源文件、页码/章节、原文片段和检索 trace。

## 6. 分析方案表单

表单是 MVP 的核心控制面，至少包括：

1. 研究问题、研究设计、目标量/estimand；
2. 数据集版本、ID、主要/次要结局、暴露、协变量、分组、时间、事件和参照水平；
3. 特殊缺失编码、重复、异常值、排除、重编码、变换和合并；
4. 统计模块与参数：描述性、组间比较、相关、线性/Logistic、缺失、生存、纵向等；
5. 诊断、敏感性分析、多重比较与报告设置；
6. 每个字段的来源标签：用户输入、数据盘点、文献证据或 Agent 建议；
7. `decisions_required`、确认人、确认时间、方案 SHA-256。

表单允许用户完整编辑。Agent 只能提交草案；用户确认后配置冻结，任何修改都使确认状态和方案指纹失效。

## 7. 服务边界

```text
apps/web/                 Vue 3 + TypeScript + Pinia
services/api/             FastAPI、鉴权、项目、资源、聊天、方案、运行 API
services/orchestrator/    主 Agent、LangGraph 工作流、Tool 路由与 SSE 事件
services/worker/          文档入库任务、MethodProfile 任务、统计执行任务
packages/contracts/       OpenAPI/Pydantic/JSON Schema 契约
integrations/medical-skill/ 现有 skill 的适配器与版本锁定
infra/                    Docker Compose、PostgreSQL/pgvector、Redis、模型配置
volumes/                  项目文件、索引、运行目录、结果产物
```

API、编排和 Worker 分离；Web 请求只创建任务和读取状态，不在请求进程中执行 R 或大型文档处理。

## 8. 关键领域对象

- `Project`：项目隔离边界。
- `Resource` / `ResourceVersion`：论文、代码、量表、字典等资源及版本。
- `Chunk`：层级文本块、结构和检索元数据。
- `MethodProfile`：方法学结构化总结与证据引用。
- `Dataset` / `DatasetVersion`：原始数据、指纹、格式和盘点结果。
- `AnalysisPlan` / `PlanRevision`：可编辑草案、确认版本和来源映射。
- `AnalysisRun`：运行状态、环境、随机种子、输入/方案指纹。
- `Artifact`：表格、图形、Word、日志、统一结果对象。
- `Job` / `AuditEvent`：后台任务与用户可见审计记录。

## 9. 运行状态机

### 方案

`draft → needs_user_input → review → confirmed → invalidated → draft`

### 分析运行

`queued → preparing → inspecting → executing → validating → reporting → completed`

异常状态：`blocked`、`failed`、`completed_with_warnings`。每个状态都持久化，前端通过 SSE 或轮询恢复。

## 10. WSL2 + Docker 本地基线

首版开发环境建议：

- WSL2 Ubuntu 作为项目工作区和命令行环境；
- Docker Desktop 或 WSL Docker Engine 提供 Compose；
- `web`、`api`、`orchestrator`、`worker`、`postgres/pgvector`、`redis` 分服务；
- R 运行环境固定在 Worker 镜像中；
- 所有数据库、索引和运行目录使用命名卷；
- `.env` 只保存模型接口、密钥和本地路径，不进入版本库；
- 生产/用户数据不挂载到源码目录，按项目目录管理并执行备份。

这种部署方式既隔离本机 Python/R 环境，也为以后迁移到服务器保留相同的容器边界。

## 11. MVP 范围

### 必须完成

- 单用户项目管理与本地持久化；
- 私有论文/指南/代码/量表/数据字典上传；
- 异步解析、结构化分块、混合检索和引用展示；
- 统计方法总结 Tool 与 `MethodProfile`；
- CSV/XLSX 数据盘点；
- 主 Agent 三种入口路由；
- 完整表单化 AnalysisPlan 编辑、校验与确认；
- 调用现有医学统计 skill 的隔离 Worker；
- 运行进度、统一结果、三线表、图形、Word 报告和审计产物；
- Docker Compose 一键启动和基础错误恢复。

### 明确不纳入首版

- 多用户协作、云端账号体系和计费；
- 公共文献库或自动联网下载；
- 自动修改患者级原始数据；
- 未确认方案的自动执行；
- 无限 Agent 群体自治；
- 在线安装任意 R/Python 依赖；
- 全自动论文结论或因果解释。

## 12. MVP 验收标准

- 新用户可在本地 Docker 环境启动完整工作台；
- 上传资源后能看到解析状态、资源类型、章节/页码和可检索内容；
- 对统计方法问题能够返回原文证据与结构化方法卡；
- 仅上传数据时能生成只读数据盘点与待确认方案；
- 数据 + 文献时能展示变量映射、文献依据和冲突项；
- 完整 Prompt 能生成可编辑方案，而非直接执行；
- 未确认方案无法创建统计执行任务；
- 运行结果可追溯到同一数据版本、方案指纹和运行环境；
- 统计诊断、警告、局限和失败状态不会被隐藏；
- 删除或重建某个项目不会影响其他项目资源。

## 13. 后续演进

- 多用户/课题组：Project 成员、RBAC、共享知识库和审计权限；
- 云端：对象存储、任务队列集群、GPU embedding、远程 R Worker；
- 更强 RAG：检索评估集、混合检索参数 AB test、冲突证据检测、跨文献比较；
- 更强统计：更多模块、敏感性分析模板、研究方案版本比较、结果复现回放。
