# 研究审阅、结果与交付闭环

更新：2026-08-21。

## 目标

本功能将统计方案的人工审阅、隔离统计运行、结果解释和研究交付物连接成可恢复、可核验、可下载的闭环。它不改变医学统计 Skill 的方法选择权：Skill 仍是可被 Agent 调用的专业工具模块；研究者始终对本次方法、数据范围和风险承担最终确认责任。

```text
草案 / 动态统计表单
  -> 确定性校验
  -> Researcher Review Packet（当前方案哈希）
  -> 研究者逐项确认
  -> API + Redis Worker 双安全门
  -> 受控统计 Skill 执行
  -> ResultBundle + 结果解释
  -> 允许列表制品 / ZIP + EXPORT_MANIFEST.json
```

## 前端工作台

- **研究审阅 Dock**：`ResearchReviewDock` 挂载在应用外壳中，而非仅聊天页面。它继续显示工作流、HITL、SSE timeline、RAG 证据和制品版本；它不能执行统计。
- **运行与审阅**：每个未确认方案均通过 `ResearcherReviewDialog` 打开正式审阅包。对数据范围、方法与参数、风险与限制三项复选确认后，才能提交确认。
- **结果与交付**：仅列出已完成的 execute run；展示已验证 ResultBundle 的样本摘要、诊断、图表/表格线索和限制性结果解释。单文件下载和 ZIP 打包均从同一页面发起。

研究者修改方案后，先前的方案/审阅包哈希立即失效，必须重新校验和重新审阅。历史完成运行仍可浏览和下载已存在的受控交付物，但不能依赖旧确认记录触发新的统计执行。

## 审阅确认 API

| API | 行为 |
|---|---|
| `GET /api/projects/{project_id}/plans/{plan_id}/review-packet` | 返回不含患者行、原始文献正文和原始文件路径的当前审阅包，以及 `review_packet_hash`。 |
| `POST /api/projects/{project_id}/plans/{plan_id}/confirmations` | 接受 `reviewed_by`、当前包哈希、`data_scope/methods/risks` 三项确认与可选评论；写入 append-only `analysis_plan` 版本。 |
| `POST /api/plans/{plan_id}/confirm` | 已退役，固定返回 `410 Gone`，不能绕过审阅记录。 |
| `POST /api/plans/{plan_id}/runs` | 只接受有效的 `researcher-review/v1` 确认、当前方案哈希和当前审阅包哈希。 |

Redis Worker 会在真正调用医学统计 Skill 前再次检查：确认状态、确定性校验、方案哈希、审阅模式、三项确认、审阅人和审阅包指纹。任何一项不成立，运行记录以安全失败结束，且不调用 R/Skill。

## 结果和交付 API

| API | 行为 |
|---|---|
| `GET /api/projects/{project_id}/runs/{run_id}/result-bundle` | 返回通过质量门的结构化 ResultBundle 与质量结论。 |
| `GET/POST /api/projects/{project_id}/runs/{run_id}/interpretation` | 读取 ResultBundle 与方案 Contract 生成或读取带推断边界的解释制品。 |
| `GET /api/projects/{project_id}/runs/{run_id}/artifacts` | 返回已声明、项目范围内、允许下载的制品和被排除的敏感制品计数。 |
| `GET /api/projects/{project_id}/runs/{run_id}/artifacts/{artifact_id}/download` | 仅接受不透明 ID 下载一个允许制品；浏览器不提供服务器路径。 |
| `POST /api/projects/{project_id}/runs/{run_id}/exports` | 创建带 `EXPORT_MANIFEST.json` 的项目私有 ZIP；可选是否包含 runtime 制品。 |
| `GET /api/projects/{project_id}/exports/{export_id}/download` | 下载已登记、项目范围内的 ZIP。 |

创建解释、EvidenceMap、科学写作草稿、审阅确认、运行状态以及 ZIP 时，都使用既有 `artifact_versions` 追加一条版本记录。ZIP 本身还被 `result_exports` 持久登记，保存文件名、校验和、manifest 和项目/运行关联。

## 下载安全策略

`services/api/app/result_delivery.py` 是独立交付边界。它只接受 Worker 已登记的相对制品路径，并同时验证：

- 运行已完成、ResultBundle 已通过质量门，且 run、plan、project 三者严格匹配；
- 实际目标必须位于精确的 `projects/{project_id}/plans/{plan_id}` 目录，拒绝越界与符号链接越界；
- 使用不透明的 `artifact_id`，拒绝浏览器提交文件系统路径；
- 排除 `source_data/`、`raw/input/patient/participant/subject` 路径、清洗数据阶段 `01_数据整理/05_*` 与 `06_*`，以及 RDS/RData/SPSS/Stata/SAS/Parquet/Feather 等患者级或模型二进制格式；
- ZIP 写入文件清单、每个允许制品的 SHA-256、方案哈希、排除列表和 `contains_patient_level_data: false`，并遵守 `MEDSTATFORGE_EXPORT_MAX_BYTES`（默认 512 MiB）。

当前为单研究者本地部署，项目范围检查是隔离边界；未来服务器多用户模式必须在这些端点外再加身份认证、项目成员授权、审计身份和短期下载令牌。

## 验收

- API 回归：92 passed、5 skipped（Docker 隔离 SQLite 套件）。
- Vue 单测：8 passed；生产构建通过。
- Compose 已升级至 Alembic `20260821_07`，API、Web、Worker 均已重建。
- 真实症状网络项目可读取已完成运行的 ResultBundle：`n=560`、14 个节点，安全交付列表 42 项，另有 6 项患者级/模型制品被自动排除。
