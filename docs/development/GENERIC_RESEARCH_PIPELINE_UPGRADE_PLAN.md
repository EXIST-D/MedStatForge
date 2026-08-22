# 通用研究管线升级蓝图

> 状态：已实施（A–H）
>
> 记录日期：2026-08-22
>
> 实施完成：2026-08-22
> 适用范围：单研究者本地部署；不引入多用户、云端协作或公共知识库。

## 1. 目标、边界与不变量

本轮不针对症状网络、三份 CSV 或任何疾病固化逻辑。目标是把 MedStatForge 演进为一条通用、可审阅、可复现、可审计的研究工程链路：

```text
多份临床数据 + 多篇私有文献 + 可审阅复现 + 多子运行综合结果
```

必须保持以下不变量：

- `Dataset` 是不可变的原子上传文件；`DataBundle` 只描述多个数据集的受审阅关系，不能由 Agent 隐式拼表。
- API、SSE、Agent、持久化摘要、版本制品与下载包不得保存或暴露患者级行、原始 ID 列表或可恢复的中间表。
- Agent 可以检索、建议、生成草案与请求澄清；不能确认统计方案、执行 R、安装包或绕过 Worker。
- 统计执行仍由固定快照的医学统计 Skill 和 Redis Worker 承担；人工确认与确认哈希门禁不变。
- 每个派生结论必须追溯到资源版本、证据块、数据包版本、方案版本和运行版本。
- 证据不足、OCR/解析失败、子运行失败与模型超时必须以显式状态出现，不能被伪装成完成。

本轮不实施：多用户/权限体系、云端协作、公共文献库、LLM 读取行级数据、任意代码执行，以及“任意论文完全自动复现”的承诺。

## 2. 目标态

```text
私有项目
├── 知识资源
│   └── 解析版本 → 章节/页级证据 → MethodProfile → 多论文综合
├── 原子数据集 Dataset
│   └── 安全聚合盘点，不向 Agent 暴露行级数据
├── 数据包 DataBundle
│   ├── 多文件成员、角色、连接规则、变量概念映射
│   └── 跨文件质量审计
├── 复现映射 ReproductionPlan
│   └── 文献方法 ↔ 数据包能力 ↔ 缺失项/人工决策
├── 组合统计方案 CompositeAnalysisPlan
│   ├── 父方案
│   └── 一个或多个子方案
├── 人工审阅与确认
└── Worker 执行
    ├── 子运行
    ├── 结果验证
    └── 综合结果包 CompositeResultBundle
```

## 3. 工作流一：通用多文件 DataBundle / CompositeAnalysisPlan

### 3.1 问题边界

用户可上传基线表、随访表、量表表、实验室指标表、暴露/结局/协变量分表、数据字典、变量编码表、多中心文件或多时间点文件。系统不能假设它们必须合并、存在相同 ID，或属于某一统计方法。

### 3.2 新的领域合同

| 对象 | 职责 |
|---|---|
| `DataBundle` | 一个研究数据包：名称、研究目的、版本、状态与成员列表 |
| `DataBundleMember` | 原子数据集在包内的角色，如主分析、随访、量表、协变量、字典、辅助 |
| `LinkSpec` | 两个成员的连接规则：键、基数、一对一/一对多、时间点、允许缺失等 |
| `BundleValidationReport` | 仅输出安全聚合结果：ID 覆盖率、重复率、连接率、字段冲突、行数变化预测 |
| `VariableConcept` | 概念层变量，如“主要结局”“疲劳”“随访时间”；可映射至多个文件字段 |
| `CompositeAnalysisPlan` | 父级统计方案，编排一个或多个子方案及依赖 |
| `CompositePlanItem` | 子方案：输入范围、方法模块、依赖、状态、确认哈希 |
| `CompositeResultBundle` | 汇总子运行，明确成功、失败、部分完成和可比性限制 |

建议由 Alembic 新增：`data_bundles`、`data_bundle_members`、`bundle_link_specs`、`bundle_validation_reports`、`variable_concepts`、`composite_analysis_plans`、`composite_plan_items`、`composite_runs`、`composite_run_items`。所有对象纳入现有 Artifact Version 链。

### 3.3 交互和运行流程

```text
上传多个数据文件
→ 每个文件独立生成 DatasetProfile
→ 用户创建数据包
→ Agent 提出可能的关联关系（建议，不自动生效）
→ 用户审阅成员角色、主键、时间点、变量概念
→ Worker 生成跨文件聚合连接审计
→ MethodSynthesis / ReproductionPlan 参考数据包能力
→ 生成组合方案草案与多个子方案
→ 人工确认父方案及全部子方案
→ Redis 编排多个子运行
→ 汇总结果、限制与可比性说明
```

### 3.4 隐私与安全边界

- 连接、标准化和临时合并只能在 Worker 临时目录完成；中间数据不得进入 API、LLM、SSE、制品索引或下载包。
- 审计输出只含计数、比例、空值率、重复率和不可逆 ID 指纹，不返回原始 ID 或行。
- 用户必须确认连接键、编码方向、单位、时间点和变量概念映射。
- Agent 可以建议“两个数据集可能可用同一键关联”，但不得执行关联。
- 任一子运行失败时，父运行必须为 `partial`；成功子结果不得被包装为完整综合结论。

### 3.5 方法模块不固化的关键设计

每个医学统计 Skill 模块新增 `AnalysisInputContract`，由模块注册表公开其输入能力：

```yaml
supported_input_modes:
  - single_dataset
  - linked_bundle
  - parallel_bundle
  - longitudinal_bundle

required_roles:
  - primary_analysis

optional_roles:
  - follow_up
  - covariates
  - codebook

requires_join_audit: true
allows_parallel_subruns: true
```

网络分析、回归、生存分析和诊断准确性等模块均由自身能力声明决定是否支持数据包；产品层不写入疾病、量表或测试案例专属判断。

### 3.6 前端交付

在现有数据盘点区域增加“数据包”工作区：

- 原子数据集与数据包并列管理；
- 选择多个数据集、设置成员角色；
- 键/时间点/变量概念映射编辑器；
- 连接关系图及安全聚合审计；
- 明确显示“可执行 / 缺人工决策 / 映射冲突 / 当前方法不支持”；
- 父方案—子方案树、确认状态与综合结果面板。

## 4. 工作流二：长 PDF 方法提取与多论文综合

### 4.1 OCR 说明

PDF 解析增强应引入 **OCR（Optical Character Recognition，光学字符识别）**；ORC 是一种列式表格数据格式，已属于数据导入支持范围，并不解决扫描 PDF 的文字识别问题。

### 4.2 解析策略：原生文本优先，OCR 按需补充

不应对每份 PDF 盲目 OCR。应采用双通道、页级选择、带质量记录的解析管线：

| 阶段 | 设计 |
|---|---|
| 原生文本提取 | 提取内嵌文本、页码、文本块、布局和标题信息 |
| 质量检测 | 计算字符覆盖率、乱码率、重复页眉页脚、空页比例、文字密度、标题连续性 |
| OCR 触发 | 扫描页、低文字覆盖页、乱码页、复杂双栏页进入 OCR 队列 |
| OCR 解析 | 独立 Docker OCR 服务，支持中英文医学 PDF 和页图像预处理 |
| 页级选择 | 保留原生/OCR 候选、质量分和最终来源；不得静默覆盖 |
| 表格处理 | 表格作为结构化候选；OCR 文本不得被伪装为可靠数值表格 |
| 人工纠正 | 用户可修正章节、标记低质量页面或要求重处理 |

每次解析产生 `ResourceParseVersion` 与 `DocumentQualityProfile`，至少记录资源哈希、解析器/OCR 版本、页码、来源、质量分、警告和派生关系。OCR 应为独立服务，避免 API 镜像携带大模型、图像依赖和长任务。

### 4.3 方法章节定位

新增 `MethodRegion`，综合标题层级、页面布局、关键词、相邻章节和质量分定位“方法 / Methods / Statistical analysis / 数据分析 / 统计学方法”等区域。MethodProfile 抽取默认优先使用高质量 MethodRegion，而非把整篇长 PDF 一次性传入模型。

### 4.4 MethodProfile 与插件化字段抽取

通用字段包括研究设计、样本、结局、暴露、协变量、数据预处理、缺失处理、比较方法、模型、敏感性分析、软件、显著性标准和报告限制。每一字段必须带有证据来源、置信度和状态。

新增 `MethodExtractorPlugin`：

- 网络分析：节点、阈值、相关类型、估计器、正则化、中心性、Bootstrap、R 包；
- 生存分析：时间零点、删失、风险集、比例风险检验；
- 回归：变量筛选、共线性、交互项、校准与验证；
- 其他模块逐步扩展。

插件只提升提取质量，不定义用户研究必须使用的方法。

### 4.5 多论文 Map/Reduce 综合

```text
每篇论文
→ 每个 MethodRegion
→ 分段 MethodFieldExtraction
→ 论文级 MethodProfile
→ 多论文同字段对齐
→ 共识 / 分歧 / 缺失 / 不可比较
→ MethodSynthesis
→ ReproductionPlan
```

- 每个字段必须附带 chunk/page 证据。
- 必填字段缺失时，制品状态必须为 `partial`，不能显示为完成。
- 论文冲突应生成冲突矩阵，供用户选择采用哪篇、采用何种规则或保留不确定性。
- `ReproductionPlan` 仅基于已审阅的 `MethodSynthesis`；每一项标记为可复现、需数据确认、Skill 不支持或文献未充分报告。

### 4.6 缓存

MethodProfile 缓存键必须包含资源解析版本、提取器版本、Prompt 版本、模型路由和合同版本；不得以论文标题或跨项目文本作为缓存键。

## 5. 工作流三：断言级证据校验

### 5.1 新合同

```text
EvidenceAssertion
├── assertion_id
├── statement
├── assertion_type       # reported / inferred / negative / recommendation
├── subject_field
├── status               # supported / contradicted / insufficient / unknown
├── confidence
├── scope                # 覆盖的论文、章节、页码范围
└── evidence_links[]
    ├── chunk_id
    ├── page / section
    ├── stance           # supports / contradicts / neutral
    └── verifier_result
```

建议持久化 `evidence_assertions` 与 `assertion_evidence_links`；断言只保存文本、引用和判定，不复制整段原始文献。

### 5.2 校验过程

```text
回答草稿
→ 识别关键断言
→ 为每个断言检索直接证据
→ 规则校验 + 结构化模型验证
→ 对“未报告/未知”执行反证检索
→ 检测冲突
→ 调整置信度、补引用或要求人工审阅
→ 生成最终回答
```

关键规则：

- “论文未报告 X”只能表示为“在当前已解析且覆盖的范围内未发现 X”，不能声称全文绝对未报告。
- 出现反证时，状态为 `contradicted`，回答、MethodProfile 和方案草案均必须展示冲突。
- 关键方法字段为 `insufficient` 或 `contradicted` 时，创建统计方案前必须进入审阅待办。

### 5.3 前端交付

- 回答和方法字段可回跳到页码、章节与来源片段；
- 每项结论显示“已支持 / 有冲突 / 证据不足”；
- 右侧证据面板同时显示支持与反驳来源；
- 审阅面板允许用户接受、修改或要求重新检索，但不得将人工偏好改写为文献事实。

## 6. RAG 质量与性能工程

### 6.1 质量、去重与版本

新增 `DocumentQualityProfile`，展示原生/OCR 质量、页级覆盖率、乱码率、页眉页脚重复率、章节识别质量、表格候选、失败原因和人工复核建议。

资源治理规则：

- 完全相同文件哈希：拒绝重复或复用派生产物；
- 规范化文本高度相似：标记疑似重复；
- 同一文献不同版本：建立关系，不静默合并；
- 重解析：保留 `ResourceParseVersion`，不得覆盖旧版本。

### 6.2 缓存层

| 对象 | 缓存键 |
|---|---|
| 解析结果 | 文件哈希 + Parser/OCR 版本 |
| 清洗/分块 | 解析版本 + Chunk 策略版本 |
| Embedding | 块文本哈希 + Embedding 模型版本 |
| MethodProfile | 资源解析版本 + 提取器版本 + Prompt 版本 |
| 检索结果 | 项目索引版本 + 查询规范化哈希 + 检索配置 |
| Rerank/证据评分 | 候选哈希 + 模型路由 + Prompt 版本 |

缓存必须随资源、索引、模型或 Prompt 版本变化而失效，不得跨项目复用私有内容。

### 6.3 版本化重建索引

```text
创建候选索引版本
→ 向量数与元数据校验
→ 抽样检索验证
→ 原子切换 active_index_version
→ 保留旧版本用于回滚
→ 异步清理过期版本
```

前端需显示：解析中、OCR 中、分块中、向量化中、候选索引校验中、已切换、失败可重试。用户查询不得命中半构建索引。

### 6.4 金标与指标

建立版本化私有金标集，只保存查询、期望来源、页码、证据块、允许结论范围与拒答/澄清要求，不含患者数据。

- Recall@K、MRR、nDCG；
- 引用正确率、断言支持率、“未报告”错误率；
- Rerank 前后增益、复杂问题拆分有效性；
- OCR 触发准确性、解析质量；
- P50/P95 检索、重排、模型调用和端到端耗时；
- 降级路径比例和原因。

## 7. 实施顺序与依赖

| 阶段 | 交付 | 依赖 | 风险 |
|---|---|---|---|
| A. 合同与迁移基线 | DataBundle、CompositePlan、解析版本、断言合同；Alembic 迁移 | 无 | 中 |
| B. 通用数据包 | 数据包 UI、成员角色、连接审计、变量概念映射 | A | 高 |
| C. 组合方案与 Worker 编排 | 父/子方案、确认哈希、子运行汇总、部分失败 | B | 高 |
| D. PDF/OCR 解析管线 | 页级质量、OCR 服务、章节定位、解析版本 | A，可与 B 并行 | 高 |
| E. 方法提取与多论文综合 | 分段抽取、插件、partial、冲突矩阵、复现映射 | D | 高 |
| F. 断言级证据校验 | Assertion、反证检索、冲突 UI、方案门禁 | D、E | 高 |
| G. 缓存与索引版本 | 去重、缓存、蓝绿索引、重建界面 | D、F | 中 |
| H. 黄金评测与完整 E2E | 脱敏金标、故障恢复、端到端回归 | B–G | 高 |

B 与 D 可并行；C 依赖 B；E 依赖 D；F 依赖 D/E。每阶段应独立提交、可回滚并保留兼容迁移路径。

## 8. 验收标准

- 多文件研究具有数据包、成员角色、连接审计、变量映射和父/子方案；没有案例专属逻辑。
- 不向 Agent、SSE、日志、下载包或版本制品暴露患者级行。
- 未审阅的数据连接、变量映射、单位/编码或方法缺失项不得执行。
- 父方案、子方案、解析版本、MethodProfile、综合、复现映射和结果包均可追溯版本。
- OCR/解析失败、证据冲突、子任务失败、模型超时均有显式状态和恢复路径。
- 每个重要方法结论有可点击来源；“未报告”结论具备覆盖范围和反证检索记录。
- 重建索引可原子切换和回滚，不影响正在进行的检索。
- 每阶段均有 Alembic 迁移测试、API 合同测试、前端交互测试、Worker 集成测试和隔离 Docker E2E。

## 9. 实施记录与验收（2026-08-22）

本蓝图的 A–H 已全部完成。实现保持通用领域合同，不以症状网络、CSV 三表或任何疾病名称作为工作流分支条件。

| 阶段 | 已交付实现 | 主要入口 / 验收 |
|---|---|---|
| A | `DataBundle`、`CompositeAnalysisPlan`、解析版本、断言、索引版本和资源关系合同；Alembic `08`–`14` | 全部由前向 Alembic 迁移管理；应用不再为这些对象调用 `create_all()` |
| B | 数据包工作区：成员角色、键/时间连接、变量概念映射、安全聚合审计与研究者确认 | `/data-bundles`、`/validate`、`/confirmations`；前端不展示患者级行 |
| C | 父/子方案、确认哈希门禁、依赖顺序和 Redis Worker 的组合运行；成功、失败、部分完成显式汇总 | `/composite-plans`、`/composite-runs`；子运行失败时父运行保持 `partial` |
| D | 原生文本优先、按页质量检测、可选 OCR 服务、解析版本、方法章节区域 | `ResourceParseVersion`、`DocumentQualityProfile`、`MethodRegion`；OCR 为独立 Docker 服务 |
| E | 按方法区域抽取、通用字段与插件字段、`partial` 状态、缓存键、Map/Reduce 方法综合和保守复现映射 | `/method-profile`、`/method-syntheses`、`/reproduction-plans`；每个字段保留页/块引用 |
| F | 断言级支持/反驳/证据不足状态；负向结论执行一次限定反证检索；按需打开原文证据 | `/evidence-assertions`；不把文献全文复制到断言或制品中 |
| G | 文件哈希去重、相似资源关系、项目范围检索缓存、蓝绿索引候选校验与原子激活/回退 | `/knowledge/index-versions`、`/knowledge/reindex`；失败候选不可成为查询索引 |
| H | 仅含合成 fixture 的 RAG 金标评测和跨域 E2E/SSE 顺序回归 | `/evaluations/rag-golden*`；API 回归 `106 passed, 5 skipped`，Vue 生产构建通过 |

### 9.1 运行时安全边界

- `DataBundle` 只保存成员、映射、连接规则和聚合质量审计，不能产生隐式拼表；跨文件数据使用需要在研究者审阅后显式进入子方案。
- Agent、SSE、ProjectState、Artifact Version、评测报告和下载制品不得持久化或发送原始患者行、原始 ID 列表或可恢复中间表。组合 Worker 只接收已确认子方案的受控引用与确认哈希。
- 方法综合、复现映射、断言和索引状态均为可追溯制品，但它们不等同于统计执行授权；统计执行仍需 `researcher-review/v1` 的人工确认以及 API/Worker 双重哈希校验。
- 解析/OCR、索引构建、缓存命中与子运行失败都有明确状态，绝不把降级、失败或 `partial` 包装成已完成。

### 9.2 验收矩阵

`services/api/tests/test_generic_research_pipeline_e2e.py` 覆盖通用多文件数据包、两篇文献、方法综合、保守复现映射、组合执行部分失败、索引失败显式化和真实 SSE 顺序。测试以敏感行哨兵值验证其不进入安全审计、ProjectState、Artifact Version 或 SSE 传输。配套单元/合同回归覆盖方法缓存与版本、断言反证、索引删除/缓存失效、RAG 金标指标及 API 项目隔离。

完整实现清单、端点、迁移和复测命令见 [GENERIC_RESEARCH_PIPELINE_IMPLEMENTATION.md](GENERIC_RESEARCH_PIPELINE_IMPLEMENTATION.md)。
