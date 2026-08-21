# 动态医学统计方案表单

## 1. 目标与边界

统计方案页不再是只覆盖“关联分析 / Logistic 回归”的固定表单。它以医学统计 skill 的
`modules/registry.yml` 与各模块 `module.yml` 为能力真源，在 API 中生成一份受控的 UI
目录；Vue 只负责渲染该目录，不能自行增加模块、编辑原始 YAML，或绕过统计确认与执行门。

页面仍然只显示数据盘点产生的变量名、变量类型、缺失率和建议角色，绝不向浏览器、Agent
状态或制品版本索引返回患者级数据行。

## 2. 已接入的模块

当前 19 个处于 `ready` 状态的 skill 模块均有专用表单、模块说明、临床注意事项及预期产物：

| 分组 | 模块 |
|---|---|
| 基础描述与比较 | 描述性统计、组间比较、相关分析 |
| 回归与纵向 | 线性回归、Logistic 回归、广义回归、混合效应模型、GEE |
| 生存、诊断与因果 | 生存分析、竞争风险、诊断准确性、倾向评分 |
| 测量与结构 | 信度效度、因子分析、测量不变性、结构方程模型 |
| 高级探索 | 缺失数据、网络分析、贝叶斯网络 |

专用组件覆盖单变量/多变量绑定、枚举选择、数值与文本参数、嵌套 EFA/CFA 参数、量表到题项映射、
参照水平与阈值映射、网络社区映射、结构方程 model syntax，以及贝叶斯白名单/黑名单边列表。

## 3. 运行链路

```text
医学统计 skill 注册表 + module.yml
  -> analysis_module_catalog.py（服务端公开、安全表单目录）
  -> GET /api/projects/{project_id}/analysis-modules?dataset_id=...
  -> Vue ModulePlanEditor + ModuleField（专用动态控件）
  -> PUT /api/projects/{project_id}/plans/{plan_id}/module-form
  -> 参数白名单、数据集变量绑定、AnalysisPlanDraft、确定性校验
  -> 私有 Skill YAML / 哈希锁定
  -> 人工 confirm
  -> Redis Worker -> R medical-analysis-skill
```

保存草案会报告“待补充项”，但不会把不完整设计伪装为可运行配置。保存成功也不代表执行授权；
`POST /api/plans/{plan_id}/confirm` 仍会执行上游 skill 配置验证、写入确认哈希。Worker 只接受
已确认、通过确定性校验且哈希匹配的方案。

## 4. API 契约

### `GET /api/projects/{project_id}/analysis-modules`

可选 `dataset_id` 必须属于同一项目。响应包含目录 schema 版本、模块 ID/版本/输出、表单 section/
field 定义与仅聚合的数据集变量摘要。

### `PUT /api/projects/{project_id}/plans/{plan_id}/module-form`

请求包含 `research`、`variables`、`data_handling`、`selected_modules` 和每个模块的
`module_parameters`。草案可在此时绑定或改绑项目内数据集。服务端拒绝：

- 其他项目的方案或数据集；
- 不在所选数据集内的变量；
- 未注册模块、字段或参数；
- 已确认方案的再次修改；
- 原始 YAML、任意路径、R 命令或患者级数据注入。

响应返回安全的 module-form、确定性校验摘要、typed `analysis_plan` 与 UI 可用的 review state；
私有路径和完整 Skill YAML 仅保存在受项目卷保护的服务端配置中。

## 5. 新增 skill 模块的接入要求

新增模块不是只写一个前端页面。必须同时完成：

1. 在 skill 注册表和 `module.yml` 将模块标为 `ready`，声明方法与产物；
2. 在 `analysis_module_catalog.py` 增加明确的模块字段、默认值、输出与临床提示；
3. 允许字段只使用受支持的专用控件，复杂结构新增组件及服务端校验；
4. 编写 API 回归，覆盖目录暴露、参数归一化、错误变量拒绝和确认前 YAML 验证；
5. 确认新模块不会扩张 Agent 的工具权限，仍经人工确认与 Worker 哈希门。

`module_catalog()` 会检查 Skill 注册表与前端目录一一对应，防止新增 ready 模块却没有专业表单，
或前端虚构一个后端无法执行的模块。

## 6. 验收

- `services/api/tests/test_analysis_module_forms.py`：所有 ready 模块、复杂映射/Syntax/边列表、跨项目拒绝、未知变量拒绝、后绑定数据集，以及真实 `confirm_plan.py` 配置验证。
- `apps/web/src/components/plans/analysisModuleForm.spec.ts`：模块默认值隔离、嵌套字段路径和本地审阅提示。
- UI 的“保存专业方案”没有确认或运行按钮；确认和执行仍在既有独立安全入口完成。
