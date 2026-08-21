# 研究审阅工作台

更新：2026-08-21。

## 定位

研究审阅 Dock 是 MedStatForge 的前端“可审阅层”，将已有的 ProjectState、SessionState、`sse-event/v1`、研究工作流和制品版本索引呈现给研究者。它不是隐藏推理展示器，也不是统计执行入口。

## 使用路径

1. 在“智能对话”右侧展开“研究审阅”。
2. 选择“发起完整研究工作流”，填写研究问题，并按需关联已上传的数据集和最多 12 份项目私有知识资源。
3. 前端创建或复用当前研究会话，调用 `POST /api/projects/{project_id}/workflows/research`。
4. 服务端运行 Parent Research Workflow；页面从 SessionState、工作流记录和持久 SSE timeline 回填进度、阶段、制品与审阅状态。
5. 若服务端触发 HITL，页面自动打开“研究者审阅”窗口；`approve/revise/cancel` 调用工作流恢复接口。
6. 即使审批通过，医学统计执行仍必须在“统计方案”页完成已有的独立确认与哈希校验，随后才可能排队给 Redis Worker。

## 页面构成

| 区域 | 组件 | 真实数据来源 | 作用 |
| --- | --- | --- | --- |
| 右侧轨道 | `ResearchReviewDock.vue` | Pinia `researchReview` | 折叠/展开，不挤占普通问答体验 |
| 概览 | `ReviewOverview.vue` | 当前工作流、阶段、HITL | 显示任务摘要、阶段计数、快捷入口与启动入口 |
| 流程 | `WorkflowTimeline.vue` | 固定的安全工作流顺序 + 状态事件 | 展示路由、方法、数据、综合、复现、方案、校验、审阅、执行、解释、写作 |
| 制品 | `ArtifactVersionPanel.vue` | `artifact.created` 与版本查询 API | 展示附加版本、哈希短指纹和原因 |
| 证据 | `RagTracePanel.vue` | 当前对话 RAG Trace / 引用 | 显示来源并跳转到项目知识库资源 |
| 追踪 | `TraceTimeline.vue` | 脱敏 `sse-event/v1` timeline | 显示节点、工具、状态与时间，不显示原始文本 |
| 审阅 | `HitlReviewDrawer.vue` | `pending_hitl` | 在暂停点给出明确的人为决定，不含执行按钮 |
| 执行审阅 | `ResearcherReviewDialog.vue` | `review-packet` | 独立审阅数据范围、方法和风险，并将确认绑定到当前哈希 |
| 结果交付 | `ResultsDelivery.vue` | ResultBundle、解释、受控制品 API | 展示已验证结果、下载单制品或带 manifest 的 ZIP |

## 状态与恢复

`apps/web/src/stores/researchReview.ts` 是单一 UI 投影层：

- 流式聊天到达的事件即时调用 `consume()`；`response.delta` 和正文 token 被直接忽略。
- 打开历史会话时，`hydrate()` 从 SessionState 的 `active_workflow_id` 读取工作流，再读取持久会话事件，因而刷新页面或 API 重启后仍能恢复。
- `event_id` 去重、`sequence_no` 单调性、最高制品版本和最多 150 条已脱敏 trace 都在 Store 内确定性处理。
- Store 只保留状态标签、制品标识/哈希、短标题与操作轨迹；不保存患者行、原始文献块、检索摘录、LLM 输出正文或链式推理。

## 可访问性与响应式

- 所有导航、流程阶段和制品行为均使用原生 `button`、`label`、`fieldset`、`dialog` 语义和可见焦点。
- 1440px 以上为三栏并排；1300px 以下 Dock 变为右侧覆盖抽屉；760px 以下侧栏压缩为图标栏、Dock 与两个审阅表单使用全宽抽屉。
- 动画尊重 `prefers-reduced-motion`。
- 图标由项目内静态的 Iconsax Free 子集提供，具体来源与许可记录见 [../assets/THIRD_PARTY_ASSETS.md](../assets/THIRD_PARTY_ASSETS.md)。

## 明确边界

- 复杂工作流启动是同步 API 调用；长耗时 RAG/模型节点由已有服务端 trace 和状态回填。统计执行只能从正式审阅包确认后排队，旧的一键确认 API 已退役。
- 前端不会凭空制造 RAG、制品或 HITL 状态；没有服务端记录时会显示明确的空状态。
- 本地单研究者部署保持现有项目隔离；多用户权限与跨项目共享不在该页面的职责范围。
- 结果下载只使用不透明制品 ID。页面不会列出原始数据、患者级清洁数据或模型二进制；ZIP 中会附带 `EXPORT_MANIFEST.json` 说明允许与排除项目。
