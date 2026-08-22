# 通用研究管线升级：A–H 实施档案

> 完成日期：2026-08-22
>
> 对应蓝图：[GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md](GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md)
>
> 适用边界：单研究者本地 Docker 部署、项目私有资源；不包含多用户、云端协作或公共知识库。

## 1. 交付结果

MedStatForge 现在可将“多份私有临床数据 + 多篇私有文献”组织为一条通用的、可审阅、可复现、可审计的工程链路：

```text
资源上传
  -> 解析版本 / 页级质量 / 按需 OCR / 方法区域
  -> MethodProfile（字段级证据，partial 显式化）
  -> 多论文 MethodSynthesis -> ReproductionPlan

数据集上传（不可变 Dataset）
  -> DataBundle（成员、连接、概念映射）
  -> 安全聚合审计 -> 研究者确认
  -> CompositeAnalysisPlan（已确认子方案、依赖、哈希）
  -> Redis Worker 子运行 -> CompositeResultBundle（completed / failed / partial）
```

这不是一个症状网络或 CSV 特例：数据包角色、连接规则、时间对齐、变量概念与组合子运行都由通用合同驱动；具体统计方法仍由独立医学统计 Skill 的模块目录决定。

## 2. A–H 功能对照

| 阶段 | 成品能力 | 关键实现 |
|---|---|---|
| A | 领域合同和持久化基线 | DataBundle、Composite、解析版本、MethodRegion、断言、索引版本和资源关系；Alembic `20260822_08`–`14` |
| B | 多文件数据包审阅 | 成员角色、键/基数/时间对齐、概念到字段的绑定、只含聚合指标的连接审计、研究者确认 |
| C | 组合方案和安全运行 | 父/子方案依赖 DAG、数据包快照、每个子方案确认哈希、Redis 编排、明确的部分失败汇总 |
| D | 文献解析与 OCR | 原生文本优先、页级质量评估、低质量页可选 OCR、解析版本保留、方法章节定位 |
| E | 长文献方法提取与综合 | MethodRegion 优先、字段证据/置信度/状态、网络/回归等插件增强、缓存、Map/Reduce 冲突矩阵、保守复现映射 |
| F | 断言级证据校验 | 支持/反驳/中性链接、负向字段一次反证检索、覆盖范围限定、按需返回片段 |
| G | RAG 性能与治理 | 精确去重、相似资源关系、项目内缓存、候选索引校验、原子 active 切换与失败隔离 |
| H | 质量评测与端到端回归 | 合成 RAG 金标、检索/引用/断言/性能指标、跨域隐私 E2E、SSE 顺序校验 |

## 3. 服务端合同和 API

### 数据包与组合方案

- `POST /api/projects/{project_id}/data-bundles` / `GET` / `PUT`：创建、查看与版本化编辑数据包。
- `POST /api/projects/{project_id}/data-bundles/{id}/validate`：生成只含行数、键覆盖、重复率、字段冲突、连接风险等安全聚合指标的审计。
- `POST /api/projects/{project_id}/data-bundles/{id}/confirmations`：要求成员、连接、映射、风险四项明确勾选。
- `POST /api/projects/{project_id}/composite-plans` / `GET`：创建和读取父/子方案编排。
- `POST /api/projects/{project_id}/composite-plans/{id}/confirmations`：锁定数据包版本、子方案确认哈希和依赖顺序。
- `POST /api/projects/{project_id}/composite-plans/{id}/runs` 与 `GET /api/projects/{project_id}/composite-runs`：将已确认子方案交给 Worker，并返回 `completed`、`failed` 或 `partial`。

### 文献、方法与断言

- `GET /api/projects/{project_id}/resources/{resource_id}/parse-versions`：读取解析/OCR/质量版本链。
- `POST` / `GET /api/resources/{resource_id}/method-profile`：按当前解析版本生成/读取带字段证据的 MethodProfile。
- 已有的项目范围 `method-syntheses`、`reproduction-plans` API 负责多论文综合与数据包/数据集映射；映射只能产生审阅意见，不能创建或执行统计运行。
- `GET /api/projects/{project_id}/evidence-assertions`：列出结构化断言与链接元数据。
- `GET /api/projects/{project_id}/evidence-assertions/{assertion_id}`：研究者打开后才返回受控来源片段。
- `POST /api/projects/{project_id}/resources/{resource_id}/evidence-assertions/verify`：按当前解析版本重新校验。

### 索引、缓存与评测

- `GET /api/projects/{project_id}/knowledge/index-versions`：显示 active/candidate/retired/failed 索引版本。
- `POST /api/projects/{project_id}/knowledge/reindex`：创建候选、完成向量/元数据校验后原子激活；失败候选不进入查询范围。
- `GET /api/evaluations/rag-golden-cases` 与 `POST /api/projects/{project_id}/evaluations/rag-golden`：运行不含用户文献或患者数据的代码内置 RAG 回归。

所有接口均由项目归属检查保护；不接受前端传来的服务器路径、数据行或任意执行指令。

## 4. 数据、版本与隐私边界

1. `Dataset` 是原始上传文件的不可变记录；`DataBundle` 只保存用户审阅过的关系，不会由 Agent 自动 merge。
2. `ArtifactVersion` 记录 canonical hash、父版本、原因、schema 版本和对象引用；禁止 `raw_rows`、`chunks`、`extracted_text` 等敏感字段。
3. ProjectState、SessionState、LangGraph checkpoint、SSE timeline 和模型调用遥测都是 reference-only。Agent 不接收患者级数据行，也没有确认、R 执行、安装依赖或任意文件访问工具。
4. 文献证据只以 chunk/page/section 引用保存在方法字段、综合与断言中；完整片段仅在研究者点击证据时，从当前项目资源按需读取。
5. 统计运行仍以 `inspect -> recommend -> validate -> human confirm -> Redis Worker -> medical skill` 为唯一闭环。Workflow/HITL 恢复、数据包确认、复现映射均不等同于执行授权。

## 5. 关键文件

```text
services/api/app/
├─ data_bundles.py              # 数据包哈希、连接聚合审计、确认合同
├─ method_extraction.py         # 章节优先提取、插件字段、partial/缓存键
├─ evidence_assertions.py       # 字段断言、反证检索、证据链接持久化
├─ rag_cache.py                 # 项目范围、版本签名检索缓存
├─ rag_retrieval.py             # L3 检索、缓存命中、合并上下文
├─ milvus_store.py              # 多索引集合、删除和候选索引安全处理
├─ rag_evaluations.py           # 合成 RAG 金标与指标
├─ method_reproduction.py       # 多论文综合、变量/数据包复现映射
├─ database.py                  # 领域记录与关系；只由 Alembic 管理
└─ worker.py                    # Composite run 的子运行编排/结果汇总

services/api/migrations/versions/
├─ 20260822_08_data_bundles.py
├─ 20260822_09_document_parse_versions.py
├─ 20260822_10_composite_analysis.py
├─ 20260822_11_method_extraction_cache.py
├─ 20260822_12_evidence_assertions.py
├─ 20260822_13_project_index_versions.py
└─ 20260822_14_resource_dedup_relationships.py

apps/web/src/components/
├─ data/DataBundleWorkspace.vue # 数据包、审计、确认和组合方案工作区
└─ knowledge/
   ├─ IndexVersionPanel.vue     # 索引版本与重建状态
   └─ ResourceList.vue          # 方法字段、断言与按需证据查看
```

## 6. 前端交付

“数据盘点”保留原子数据集视图，同时新增“数据包与组合方案”视图。研究者可在同一处选择成员、定义角色与链接、绑定概念、阅读不含患者行的审计、完成确认，再创建/确认/排队组合方案。知识库显示解析、方法字段、支持/冲突/不足断言和索引版本；证据片段只在明确展开时请求。

## 7. 验证证据

已在 Docker API 镜像中以独立 SQLite 数据库运行：

```text
106 passed, 5 skipped
```

其中 `test_generic_research_pipeline_e2e.py` 检验跨阶段主路径，并以 `SENSITIVE_ROW_NEVER_EXPORT` 哨兵断言敏感行值不出现在安全审计、Artifact Version、ProjectState 或 SSE。定向回归还覆盖：方法提取版本缓存、断言反证、索引删除与缓存失效、RAG 金标 API。

Vue 已完成 `vue-tsc -b && vite build`。Compose 已重建 API、Worker、Web、OCR；运行数据库 Alembic revision 为 `20260822_14 (head)`。OCR 服务健康表示服务可用；不同扫描件的 OCR 质量仍会按文件/页显示，不能被健康检查替代。

## 8. 运维说明

- 发布时先由 API/Worker 的启动门执行 `alembic upgrade head`；迁移仅前向添加表/列/索引，历史迁移不应修改。
- 重建项目索引前端会创建候选版本；查询只读取 active 版本。删除资源时会清理所有项目索引快照中的对应向量，并让项目签名变化以避免旧缓存复用。
- RAG 金标是部署回归工具，不是用户文献质量的替代评估。用户项目的低质量页、OCR 失败、断言冲突与方法字段缺失都必须在审阅界面明确处理。
