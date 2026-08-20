# 多篇论文方法综合与复现映射

> 状态：已实施（2026-08-20）。适用于单研究者、本地 Docker、项目私有知识资源与数据集。

## 1. 两种制品的边界

```text
私有文献 A/B/C
  -> Methodology Agent × N（最多 4 路并行）
  -> MethodProfile[]
  -> MethodSynthesis                    # 论文间共同方法、差异、冲突、缺口

DatasetProfile（只含聚合变量盘点）
  + MethodSynthesis + MethodProfile[]
  -> ReproductionPlan                   # 方法—变量的保守映射
  -> Statistical Planner
  -> AnalysisPlanDraft -> validate -> human confirm -> Redis Worker
```

- `MethodSynthesis` 是 evidence-bound 的 Map-Reduce 产物：共同方法只在每份输入 `MethodProfile` 都出现时才会列出；差异、变量角色冲突和无法确定的信息不会被模型“补齐”。
- `ReproductionPlan` 是审阅制品，不是 `AnalysisPlan`，更不是执行授权。它把每一种论文方法标记为直接可复现、需要适配或不可复现，并说明变量绑定、缺失字段与假设。
- 两个制品都只保存资源 ID、变量名、方法名、块 ID 引用、哈希和决策，不保存文献正文、RAG 片段、原始 CSV 行或患者数据。

## 2. 真实执行链路

1. 用户选择当前项目内 2–12 份论文、代码、量表说明或方法规范。
2. 同一个 `Methodology Agent` 对每份资源并行执行受限检索与 MethodProfile 提取；若中文问题与英文方法段落没有词法命中，会仅在该用户已选资源内回退到其章节块，避免误报“无方法证据”。
3. `methodology_synthesis` 的 Contract-only reduce 汇总共同/差异方法、共同结局和协变量、预处理/敏感性模式、冲突与未决问题。候选方法必须存在于 Docker 内医学统计 skill 的模块注册表。
4. 数据探索只输出 `DatasetProfile`。复现 mapper 只比较字段名、候选角色及已注册 skill 模块；精确字段匹配才是直接可复现，唯一候选角色替代是“需适配”，多候选或缺失字段是不可复现。
5. 后续统计规划只能读取这两个制品生成可编辑 `AnalysisPlanDraft`；确认、队列和 R 执行仍使用原有独立安全门。

对生存分析，`event` / `time` 会被视作专门字段，绝不因为存在一个泛化 outcome 就自动替换。

## 3. 持久化、版本与项目状态

- Alembic revision `20260820_04` 新增 `method_syntheses` 与 `reproduction_plans`；业务表是当前制品事实，`artifact_versions` 是 append-only 哈希版本链。
- `ProjectState` 增加 `method_synthesis_ids` 与 `reproduction_plan_ids`，并生成到各制品的项目范围 URI。
- Parent LangGraph 在 `Methodology × N || Data Explorer` 完成后，串行执行 Reduce 和 Mapping，再交给 Statistical Planner。checkpoint 仅保存 Contract/ID，临时 `EvidenceBundle` 不会持久化。
- 会话型主 Agent 可调用 `synthesize_multi_paper_methods` 与 `create_method_reproduction_mapping`；这两个函数工具由 API 闭包固定 `project_id`，不能访问其他项目，也不能调用 confirm/execute。

## 4. API

- `POST /api/projects/{project_id}/method-syntheses`
- `GET /api/projects/{project_id}/method-syntheses`
- `GET /api/projects/{project_id}/method-syntheses/{synthesis_id}`
- `POST /api/projects/{project_id}/reproduction-plans`
- `GET /api/projects/{project_id}/reproduction-plans`
- `GET /api/projects/{project_id}/reproduction-plans/{reproduction_plan_id}`
- `GET /api/projects/{project_id}/artifacts/{type}/{id}/versions`

跨项目 MethodSynthesis 的读取、映射与版本查询均按项目范围拒绝。缺少 source `MethodProfile`、资源或数据集时会返回明确的 409/422，而不是推测变量或统计方法。

## 5. 不变的安全结论

```text
MethodSynthesis / ReproductionPlan
  != AnalysisPlan approval
  != confirm_plan
  != execute_analysis
```

任何直接或适配后的方法都必须被研究者在表单化 `AnalysisPlan` 中重新审阅、通过确定性校验、明确确认并锁定哈希，才可能进入 Redis Worker 和医学统计 skill。
