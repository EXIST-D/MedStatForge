# Medical Research Multi-Agent Architecture v1.0

> 医学文献理解、方法学复现、医学统计分析与科学写作一体化 Agent 工作台架构方案
> Status: Proposed Architecture v1.0
> Target Runtime: LangGraph + LangChain `create_agent` + Existing RAG + Existing Medical Statistical Runtime
> 核心原则：**Single Assistant UX + Hierarchical Multi-Agent Reasoning + Deterministic Workflow + Human-Gated Statistical Execution**

---

# 1. 文档目的

本方案用于指导当前医学科研 AI Agent 项目从：

```text
Single Main Agent
+
RAG / Data / Method / Analysis Tools
```

逐步演进为：

```text
Research Orchestrator
+
Specialist SubAgents
+
Structured Research Contracts
+
LangGraph Stateful Workflow
+
Human-in-the-loop
+
Deterministic Statistical Runtime
```

目标不是为了引入更多 Agent，而是解决当前系统中以下实际问题：

1. 专业能力虽然以“文献方法 Agent”“数据探索 Agent”等名称存在，但本质仍属于主 Agent 内部工具；
2. 不同专业能力之间缺乏独立 Prompt；
3. 缺乏独立 Agent Working State；
4. 缺乏统一输入输出 Contract；
5. 缺乏专业级 Quality Gate；
6. 多文献、多步骤研究任务缺少明确的并行和串行执行协议；
7. 主 Agent 容易逐渐承担过多医学、统计、文献和写作推理；
8. Agent 之间容易通过自然语言隐式传递状态，导致不可审计、不可验证；
9. 科研项目长期状态不应继续依赖聊天上下文保存；
10. 后续增加专业能力时，如果继续堆积工具，将导致主 Agent Prompt 和 Tool Registry 持续膨胀。

本方案要求在**不破坏当前安全边界和已验证基础设施**的前提下完成架构升级。

---

# 2. 当前系统基线

当前 Agent 架构：

```mermaid
flowchart TD
  U["用户消息"] --> S["会话 / 持久笔记 / HITL 状态"]
  S --> M["主 Agent<br/>LangChain create_agent"]

  M -->|按需调用| K["知识库检索工具"]
  M -->|按需调用| D["数据盘点工具"]
  M -->|按需调用| P["MethodProfile 工具"]
  M -->|按需调用| A["方案草案工具"]
  M -->|按需调用| R["结果解释工具"]

  K --> G["LangGraph RAG"]
  G --> T["SSE Trace / 引用 / 回答"]

  A --> C["确认门"]
  C --> W["Redis Worker + 医学统计 Skill"]
```

## 2.1 当前架构中必须保留的设计

以下设计已经正确，不应因为 Multi-Agent 重构而破坏。

### 2.1.1 Statistical Execution 不向 LLM 开放

LLM 不应拥有以下能力：

```text
confirm_plan
execute_plan
run_r
run_pipeline
modify_raw_data
bypass_confirmation
```

统计执行必须继续位于 deterministic backend。

---

### 2.1.2 Human Confirmation Gate 必须保留

系统应继续遵循：

```text
inspect
  ↓
recommend
  ↓
draft
  ↓
validate
  ↓
human confirm
  ↓
execute
  ↓
report
```

复杂医学统计分析不得因为 Agent 判断“方案明确”而绕过用户确认。

---

### 2.1.3 项目级数据隔离必须保留

所有 Tool / Agent invocation 必须带：

```text
user_id
project_id
```

或者内部等价的授权上下文。

禁止：

```text
Project A Agent
读取
Project B Documents / Dataset / Run / Artifacts
```

---

### 2.1.4 Redis Worker 保留

耗时统计任务继续：

```text
API
 ↓
Job
 ↓
Redis Queue
 ↓
Worker
 ↓
Medical Statistical Runtime
```

不得让 LangGraph HTTP 请求长期同步执行 R Pipeline。

---

### 2.1.5 SSE / Trace 保留

Agent、RAG、HITL、统计任务等状态继续通过统一事件流向前端暴露。

---

# 3. 当前主要架构问题

当前架构并不存在严重错误。

问题主要是：

> **Agent abstraction 尚未建立。**

当前：

```text
Main Agent

├── retrieval_tool()
├── inspect_data_tool()
├── method_profile_tool()
├── draft_analysis_tool()
└── interpret_result_tool()
```

从运行结构看仍然是：

```text
一个大 Agent
+
很多专业 Tool
```

因此：

- 所有专业推理共享 Main Prompt；
- 所有专业任务共享 Main State；
- Tool 输出可能偏自然语言；
- 主 Agent 需要理解所有领域输出；
- 无法独立评价某个专业 Agent；
- 无法独立更换某个 Agent 使用的模型；
- 无法独立设置工具权限；
- 无法可靠进行 multi-paper parallel processing；
- 无法明确保证 Statistical Planner 不具备 Execution 权限；
- Writing Agent 与 Statistical Result 之间缺乏可靠证据 Contract。

---

# 4. 架构目标

目标架构不是：

```text
很多 Agent 自由互相对话
```

也不是：

```text
Agent Swarm
```

目标架构是：

# Hierarchical Multi-Agent System

即：

```text
               Research Orchestrator
                        │
          ┌─────────────┼─────────────┐
          ▼             ▼             ▼
      Evidence      Methodology      Data
       Agent           Agent         Agent
          │             │             │
          └─────────────┼─────────────┘
                        ▼
             Statistical Planner
                        │
                AnalysisPlan
                        │
             Deterministic Layer
                        │
                     HITL
                        │
                 Stats Runtime
                        │
              AnalysisResultBundle
                        │
               Result Interpreter
                        │
              Scientific Writer
                        │
                  Quality Gate
```

核心特点：

> 主 Agent 始终掌握用户会话。

专业 Agent：

> 是主 Agent 可以调度的 bounded specialist。

---

# 5. 总体目标架构

```mermaid
flowchart TD

    U["User<br/>Chat / PDF / Dataset"] --> API["Conversation API"]

    API --> SESSION["Session Context Loader"]

    SESSION --> ROUTE["Request Router"]

    ROUTE --> ORCH["Research Orchestrator"]

    %% Simple tasks
    ORCH -->|Simple conversation| DIRECT["Direct Response"]
    ORCH -->|Simple document QA| RAG["RAG Tool"]
    RAG --> DIRECT

    %% Specialist Agents
    ORCH -->|Evidence synthesis| E["Evidence Agent"]
    ORCH -->|Method extraction| M["Methodology Agent"]
    ORCH -->|Dataset understanding| D["Data Explorer Agent"]
    ORCH -->|Analysis planning| S["Statistical Planning Agent"]
    ORCH -->|Result interpretation| RI["Result Interpretation Agent"]
    ORCH -->|Scientific writing| SW["Scientific Writing Agent"]

    %% Shared infrastructure
    E --> KB["RAG / Retrieval / Citation"]
    M --> KB
    M --> MCP["MethodProfile Builder"]

    D --> DI["Read-only Data Inspection"]

    S --> MR["Method Registry / Statistical Rules"]

    MCP --> S
    DI --> S

    %% plan
    S --> AP["AnalysisPlanDraft"]

    AP --> PV["Deterministic Plan Validator"]

    PV --> HITL["Human Confirmation Gate"]

    HITL -->|Modify| S

    HITL -->|Approved| JOB["Execution Job"]

    JOB --> REDIS["Redis Worker"]

    REDIS --> STAT["Medical Statistical Runtime"]

    %% validated result
    STAT --> RB["AnalysisResultBundle"]

    RB --> RI

    RI --> QA["Scientific QA"]

    RB --> SW
    KB --> SW
    RI --> SW

    SW --> QA

    QA --> ORCH

    ORCH --> RESPONSE["Final Response / Artifact"]

    %% project state
    ORCH -.-> PS["ProjectState"]
    E -.-> PS
    M -.-> PS
    D -.-> PS
    S -.-> PS
    RI -.-> PS
    SW -.-> PS
```

---

# 6. 一个非常重要的边界：Agent、Tool 与 Runtime 必须区分

系统中所有能力必须按以下规则分类。

## 6.1 Agent

适用于：

> 需要语言模型进行专业判断和推理。

例如：

```text
分析论文研究设计
判断统计方法逻辑
比较多篇论文的方法
根据研究问题制定分析策略
解释统计结果
撰写 Results / Discussion
```

---

## 6.2 Tool

适用于：

> 明确输入 → 明确执行 → 明确输出。

例如：

```text
search_chunks()
fetch_document_section()
calculate_missing_rate()
read_dataset_schema()
resolve_citation()
fetch_analysis_result()
```

---

## 6.3 Deterministic Runtime

适用于：

> 必须严格可复现、可验证、可审计的操作。

例如：

```text
data cleaning
statistical execution
R model fitting
table generation
figure generation
hash verification
result validation
artifact generation
```

---

# 7. Agent 清单

v1 不建议超过以下 6 个 Specialist Agent。

```text
Research Orchestrator

Evidence Agent

Methodology Agent

Data Explorer Agent

Statistical Planning Agent

Result Interpretation Agent

Scientific Writing Agent
```

Reviewer 不建议初期作为常驻 Agent。

Reviewer 更适合作为：

```text
Quality Layer
```

按需要运行。

---

# 8. Research Orchestrator

## 8.1 职责

Research Orchestrator 是用户唯一直接交互对象。

负责：

```text
Understand
↓
Route
↓
Plan
↓
Delegate
↓
Synthesize
↓
Respond
```

---

## 8.2 不应该负责

Orchestrator 不应该自行完成复杂：

```text
论文方法学拆解

多论文统计方法比较

完整数据结构理解

统计方案设计

复杂统计结果解释

论文 Results / Discussion 写作
```

---

## 8.3 Orchestrator 可以直接完成的任务

普通：

```text
什么是 logistic regression？
```

直接回答。

---

简单 RAG：

```text
这篇论文样本量是多少？
```

直接：

```text
orchestrator
 → rag.search
 → response
```

不调用 Evidence Agent。

---

复杂文献：

```text
综合这 8 篇文章说明目前有哪些主要方法学路线。
```

调用 Evidence Agent。

---

方法复现：

```text
把这篇文章的统计流程完整拆出来。
```

调用 Methodology Agent。

---

复杂项目：

```text
参考这三篇文章，对我上传的数据制定分析方案。
```

进入 Research Workflow。

---

# 9. Request Router

Router 不建议独立为 LLM Agent。

它属于：

```text
structured routing layer
```

输出建议定义为：

```python
class RequestRoute(BaseModel):
    intent: Literal[
        "direct_chat",
        "rag_qa",
        "evidence_synthesis",
        "method_extraction",
        "data_exploration",
        "analysis_planning",
        "method_reproduction",
        "result_interpretation",
        "scientific_writing",
        "full_research_workflow",
    ]

    complexity: Literal[
        "simple",
        "specialist",
        "workflow"
    ]

    required_agents: list[str]

    required_artifacts: list[str]

    parallelizable: bool
```

Router 可以由：

```text
规则
+
轻量 LLM structured output
```

共同完成。

不应成为一个可以自由调用 Tool 的 Agent。

---

# 10. Evidence Agent

## 10.1 职责

负责：

```text
literature retrieval
evidence synthesis
cross-document comparison
claim grounding
citation collection
```

---

## 10.2 Tool 权限

允许：

```text
rag.search
rag.hybrid_search
rag.rerank
document.fetch_section
document.fetch_chunk
citation.resolve
metadata.read
```

禁止：

```text
dataset.write
statistics.execute
analysis.confirm
artifact.delete
```

---

## 10.3 输出

不应只输出文本。

建议输出：

```python
class EvidenceItem(BaseModel):
    claim: str

    document_id: str

    section: str | None

    page: int | None

    chunk_id: str | None

    evidence_text: str | None

    confidence: float


class EvidenceBundle(BaseModel):

    topic: str

    synthesis: str

    evidence: list[EvidenceItem]

    agreements: list[str]

    disagreements: list[str]

    uncertainties: list[str]
```

---

# 11. Methodology Agent

Methodology Agent 应成为整个系统最重要的 Specialist Agent 之一。

Evidence Agent 回答：

```text
论文说了什么
```

Methodology Agent 回答：

```text
论文究竟是怎么做的
```

---

# 12. Methodology Agent 输入

```text
ResearchQuestion optional

Document

Retrieved Methods sections

Supplementary materials

Tables

Statistical analysis section

Outcome definition

Study design evidence
```

---

# 13. MethodProfile Contract

所有论文方法学分析最终必须产生：

```python
class VariableRole(BaseModel):
    name: str

    role: Literal[
        "outcome",
        "exposure",
        "predictor",
        "covariate",
        "mediator",
        "moderator",
        "group",
        "time",
        "event",
        "unknown",
    ]

    evidence_refs: list[str]


class StatisticalMethod(BaseModel):
    method: str

    purpose: str

    outcome: list[str]

    predictors: list[str]

    covariates: list[str]

    assumptions: list[str]

    diagnostics: list[str]

    effect_measure: str | None

    confidence_interval: str | None

    software: str | None

    packages: list[str]

    evidence_refs: list[str]


class MethodProfile(BaseModel):

    profile_id: str

    document_id: str

    study_design: str | None

    population: str | None

    sample_size: int | None

    primary_outcomes: list[str]

    secondary_outcomes: list[str]

    variables: list[VariableRole]

    preprocessing: list[str]

    missing_data_strategy: str | None

    descriptive_analysis: list[str]

    statistical_methods: list[StatisticalMethod]

    model_selection_strategy: str | None

    sensitivity_analysis: list[str]

    subgroup_analysis: list[str]

    multiple_testing_strategy: str | None

    tables: list[str]

    figures: list[str]

    reproducible_steps: list[str]

    unavailable_information: list[str]

    inferred_information: list[str]

    evidence_refs: list[str]

    confidence: float
```

必须明确区分：

```text
EXTRACTED

INFERRED

UNKNOWN
```

禁止将 Agent 推断伪装成论文原文方法。

---

# 14. 多篇论文 Method Extraction

多篇论文必须支持 Map-Reduce。

例如：

```text
Paper A ─────► MethodologyAgent ─────► MethodProfile A
Paper B ─────► MethodologyAgent ─────► MethodProfile B
Paper C ─────► MethodologyAgent ─────► MethodProfile C
Paper D ─────► MethodologyAgent ─────► MethodProfile D
```

允许并行：

```text
MethodologyAgent × N
```

不是创建 N 个不同 Agent。

只是同一个 Agent Definition 的并行 invocation。

完成后：

```text
MethodProfile[]
      ↓
Method Synthesis
```

---

# 15. Method Synthesis

多篇论文之后产生：

```python
class MethodSynthesis(BaseModel):

    profile_ids: list[str]

    common_methods: list[str]

    differing_methods: list[str]

    common_covariates: list[str]

    common_outcomes: list[str]

    preprocessing_patterns: list[str]

    sensitivity_patterns: list[str]

    recommended_reproduction_candidates: list[str]

    conflicts: list[str]

    unresolved_questions: list[str]
```

Method Synthesis 可以由 Methodology Agent 的 synthesis mode 完成。

不建议另建一个 Agent。

---

# 16. Data Explorer Agent

## 16.1 职责

Data Explorer 负责：

```text
Dataset semantic understanding
Variable role candidates
Data quality interpretation
Research-variable mapping
```

注意：

真正计算：

```text
N
missing
unique
range
frequency
duplicates
```

必须由 deterministic inspection tool 完成。

Agent 负责解释这些信息。

---

# 17. Data Explorer 权限

只能：

```text
READ
INSPECT
DESCRIBE
RECOMMEND
```

禁止：

```text
DELETE

MODIFY

RECODE

IMPUTE

DROP

EXECUTE MODEL
```

---

# 18. DatasetProfile

```python
class VariableProfile(BaseModel):

    name: str

    dtype: str

    semantic_type: str | None

    n_missing: int

    missing_rate: float

    unique_count: int

    possible_role: list[str]

    warnings: list[str]


class DatasetProfile(BaseModel):

    dataset_id: str

    sha256: str

    rows: int

    columns: int

    variables: list[VariableProfile]

    duplicate_rows: int

    candidate_outcomes: list[str]

    candidate_exposures: list[str]

    candidate_groups: list[str]

    candidate_covariates: list[str]

    candidate_time_variables: list[str]

    candidate_event_variables: list[str]

    scale_candidates: list[str]

    data_quality_warnings: list[str]

    decisions_required: list[str]
```

---

# 19. Statistical Planning Agent

Statistical Planning Agent 的唯一核心问题是：

> **这个研究应该怎么分析？**

不是：

> 帮用户运行分析。

---

# 20. Statistical Planning Agent 输入

必须使用结构化信息：

```text
StudyContext

ResearchQuestion

DatasetProfile

MethodProfile[]

MethodSynthesis optional

User constraints

Statistical Method Registry
```

---

# 21. Statistical Planning Agent 权限

允许：

```text
read_dataset_profile

read_method_profile

read_project_context

read_method_registry

read_statistical_guidance
```

禁止：

```text
run_model

run_R

execute_analysis

confirm_analysis

modify_dataset

install_package
```

这一权限边界必须通过代码 Tool Registry 实现。

不能仅依靠 Prompt。

---

# 22. AnalysisPlanDraft

```python
class AnalysisStep(BaseModel):

    step_id: str

    method: str

    purpose: str

    outcome: list[str]

    predictors: list[str]

    covariates: list[str]

    parameters: dict

    assumptions: list[str]

    diagnostics: list[str]

    alternatives: list[str]

    literature_basis: list[str]


class AnalysisPlanDraft(BaseModel):

    plan_id: str

    project_id: str

    research_question: str

    study_design: str

    primary_outcomes: list[str]

    exposures: list[str]

    groups: list[str]

    covariates: list[str]

    analysis_steps: list[AnalysisStep]

    missing_data_strategy: str | None

    exclusion_strategy: str | None

    multiple_testing_strategy: str | None

    sensitivity_analysis: list[str]

    data_feasibility: list[str]

    limitations: list[str]

    decisions_required: list[str]

    warnings: list[str]
```

---

# 23. Statistical Planning 不等于 Statistical Runtime

必须严格保持：

```text
Statistical Planning Agent
        │
        ▼
AnalysisPlanDraft
        │
        ▼
Deterministic Validator
        │
        ▼
Human Approval
        │
────────────────────────────
        LLM Boundary
────────────────────────────
        │
        ▼
Statistical Runtime
```

这是系统最重要的安全边界之一。

---

# 24. Deterministic Plan Validator

Agent 创建 AnalysisPlanDraft 后不得直接进入 HITL。

必须先经过：

```text
Plan Validator
```

Validator 至少检查：

```text
是否存在 primary outcome

变量是否真实存在

分类变量 levels 是否明确

reference group 是否明确

event level 是否明确

missing strategy 是否明确

所有 analysis step 是否存在对应统计模块

是否有 unresolved decisions

是否调用未支持模块

是否存在明显输入冲突

dataset SHA 是否匹配

project ownership 是否匹配
```

结果：

```python
class PlanValidationResult(BaseModel):

    valid: bool

    errors: list[str]

    warnings: list[str]

    decisions_required: list[str]
```

只有：

```text
errors == []
```

才能进入 HITL。

---

# 25. Human-in-the-loop

HITL 必须成为正式 Graph Node：

```text
AnalysisPlanDraft
        ↓
PlanValidator
        ↓
ApprovalPayload
        ↓
interrupt()
        ↓
User
```

---

# 26. ApprovalPayload

不能只问：

```text
是否执行？
```

应该向用户展示：

```text
研究问题

研究设计

主要结局

主要暴露 / 分组

协变量

参照组

事件定义

数据清洗策略

缺失处理

统计方法

诊断

敏感性分析

可能限制

待用户确认事项
```

建议：

```python
class ApprovalPayload(BaseModel):

    plan_id: str

    plan_hash: str

    summary: str

    critical_decisions: list[str]

    warnings: list[str]

    executable_modules: list[str]
```

---

# 27. Plan Hash

用户确认时生成：

```text
analysis_plan_hash
```

之后如果：

```text
Outcome

Predictor

Reference group

Missing strategy

Cleaning

Model

Parameters
```

任何关键内容发生改变：

```text
previous approval invalid
```

必须重新确认。

---

# 28. Statistical Runtime

现有：

```text
medical-analysis-orchestrator
```

继续作为独立执行 Runtime。

不建议把它重新实现成 Agent。

架构角色：

```text
Medical Statistical Runtime
```

或者未来可以命名：

```text
Medical Analysis Engine
```

---

# 29. Runtime 输入

只能消费：

```text
Validated
+
User Confirmed
+
Hash Locked
AnalysisPlan
```

禁止接受：

```text
raw natural-language LLM request
```

直接开始统计执行。

---

# 30. Runtime 输出

统一形成：

# AnalysisResultBundle

---

# 31. AnalysisResultBundle

```python
class EffectEstimate(BaseModel):

    model_id: str

    term: str

    estimate: float | None

    standard_error: float | None

    ci_low: float | None

    ci_high: float | None

    p_value: float | None

    effect_type: str | None


class AnalysisResultBundle(BaseModel):

    run_id: str

    project_id: str

    dataset_id: str

    dataset_sha256: str

    analysis_plan_id: str

    analysis_plan_hash: str

    status: str

    sample_summary: dict

    model_results: list[dict]

    effect_estimates: list[EffectEstimate]

    diagnostics: list[dict]

    sensitivity_results: list[dict]

    tables: list[str]

    figures: list[str]

    source_data: list[str]

    model_objects: list[str]

    warnings: list[str]

    runtime_manifest: str

    created_at: str
```

此对象应成为：

> **所有结果解释和科学写作的唯一统计真相来源。**

---

# 32. Result Interpretation Agent

Result Interpretation Agent 只能解释：

```text
Validated AnalysisResultBundle
```

原则上禁止重新读取原始数据并重新计算结果。

---

# 33. Result Interpretation Agent 职责

负责区分：

```text
Statistical Result

Statistical Interpretation

Clinical Interpretation

Inference Boundary

Limitation
```

例如：

```text
Result:
OR = ...

Interpretation:
Higher X was associated with higher odds of Y.

Boundary:
Cross-sectional design does not support causal inference.
```

---

# 34. ResultInterpretation Contract

```python
class ResultInterpretation(BaseModel):

    run_id: str

    main_findings: list[str]

    effect_interpretations: list[str]

    non_significant_findings: list[str]

    diagnostic_findings: list[str]

    sensitivity_findings: list[str]

    clinical_interpretations: list[str]

    limitations: list[str]

    prohibited_inferences: list[str]

    evidence_refs: list[str]

    warnings: list[str]
```

---

# 35. Scientific Writing Agent

Scientific Writing Agent 负责：

```text
Abstract

Introduction support

Methods

Results

Discussion

Conclusion

Structured report
```

但是其访问边界必须严格。

---

# 36. Scientific Writing Agent 输入

允许：

```text
StudyContext

EvidenceBundle

MethodProfile

Approved AnalysisPlan

AnalysisResultBundle

ResultInterpretation

Writing Requirements
```

不应该默认：

```text
重新扫描所有原始数据

重新分析统计结果

自行改变研究方法
```

---

# 37. EvidenceMap

科学写作系统必须建立：

# EvidenceMap

因为论文中主要 claim 应能追溯到：

```text
Literature Evidence

or

Statistical Evidence
```

---

# 38. EvidenceMap Contract

```python
class EvidenceReference(BaseModel):

    type: Literal[
        "literature",
        "analysis",
        "table",
        "figure",
        "method"
    ]

    source_id: str

    locator: str | None


class ScientificClaim(BaseModel):

    claim_id: str

    claim: str

    claim_type: str

    evidence: list[EvidenceReference]

    inference_level: str

    confidence: float


class EvidenceMap(BaseModel):

    project_id: str

    claims: list[ScientificClaim]
```

---

# 39. Scientific Writing 不允许自动升级结论

禁止：

```text
P < 0.05
↓
automatically claim important clinical effect
```

禁止：

```text
association
↓
causal language
```

禁止：

```text
network edge
↓
causal mechanism
```

禁止：

```text
Bayesian network direction
↓
confirmed causal pathway
```

Writing Agent 必须服从 EvidenceMap 和 Study Design Boundary。

---

# 40. Reviewer / QA Layer

v1 不建议建立独立永久 Reviewer Agent。

推荐：

```text
Scientific QA Layer
```

包含：

```text
Deterministic QA
+
LLM QA
```

---

# 41. Deterministic QA

可自动验证：

```text
所有数字是否存在于 ResultBundle

CI 是否匹配

P value 是否匹配

run_id 是否统一

analysis_plan_hash 是否统一

引用 document_id 是否存在

Table ID 是否存在

Figure ID 是否存在

引用 page/chunk 是否存在

Methods 描述是否存在对应执行模块
```

---

# 42. LLM Scientific QA

负责检查：

```text
是否存在因果过度推断

是否超出研究设计

是否超出统计证据

是否把 non-significant 写成 equivalence

Discussion 是否超出文献支持

Methods 是否与实际执行一致

是否存在医学意义过度解释

是否遗漏关键限制
```

---

# 43. State Architecture

Multi-Agent 不应该意味着：

```text
每个 Agent 保存完整聊天历史
```

推荐四层状态：

```text
SessionState

ProjectState

AgentWorkingState

ExecutionState
```

---

# 44. SessionState

保存当前会话状态：

```python
class SessionState(BaseModel):

    thread_id: str

    user_id: str

    project_id: str | None

    messages: list

    current_intent: str | None

    active_task_id: str | None

    pending_hitl_id: str | None
```

---

# 45. ProjectState

ProjectState 是科研项目长期状态。

这是整个系统除统计 Runtime 之外最重要的核心模型。

```python
class ProjectState(BaseModel):

    project_id: str

    user_id: str

    research_context: dict

    document_ids: list[str]

    dataset_ids: list[str]

    method_profile_ids: list[str]

    dataset_profile_ids: list[str]

    analysis_plan_ids: list[str]

    analysis_run_ids: list[str]

    evidence_map_ids: list[str]

    manuscript_ids: list[str]

    decisions: list[dict]

    warnings: list[str]
```

不要直接把：

```text
完整 PDF

完整 Dataset

所有 RAG chunks

完整 Result JSON
```

塞进 ProjectState。

只保存 references。

---

# 46. AgentWorkingState

每一个 Specialist Agent 应拥有自己的短生命周期 Working State。

例如：

```python
class MethodologyAgentState(TypedDict):

    task_id: str

    project_id: str

    document_ids: list[str]

    retrieved_sections: list[dict]

    candidate_methods: list[dict]

    unresolved_items: list[str]

    evidence_refs: list[str]

    method_profile: dict | None

    qa_status: str | None
```

Agent 完成后只把：

```text
MethodProfile

EvidenceRefs

Warnings
```

持久化。

不要持久化大量内部 reasoning conversation。

---

# 47. ExecutionState

统计任务单独维护：

```python
class ExecutionState(BaseModel):

    execution_id: str

    project_id: str

    plan_id: str

    plan_hash: str

    job_id: str | None

    run_id: str | None

    status: Literal[
        "draft",
        "awaiting_confirmation",
        "approved",
        "queued",
        "running",
        "completed",
        "failed",
    ]

    created_at: str

    updated_at: str
```

---

# 48. Agent Handoff Protocol

Agent 与 Agent 之间禁止主要通过：

```text
自然语言聊天消息
```

通信。

统一：

```text
AgentTask
↓
Agent
↓
AgentResult
```

---

# 49. AgentTask

```python
class AgentTask(BaseModel):

    task_id: str

    project_id: str

    agent_type: str

    objective: str

    input_artifact_refs: list[str]

    constraints: list[str]

    allowed_tools: list[str]

    expected_output_schema: str

    acceptance_criteria: list[str]

    context_budget: int | None
```

---

# 50. AgentResult

```python
class AgentResult(BaseModel):

    task_id: str

    agent_type: str

    status: Literal[
        "success",
        "partial",
        "failed",
        "needs_input"
    ]

    artifact_refs: list[str]

    summary: str

    evidence_refs: list[str]

    warnings: list[str]

    unresolved_questions: list[str]

    schema_valid: bool

    quality_score: float | None

    metadata: dict
```

---

# 51. Agent 输出必须 Structured

所有 Specialist Agent 优先使用：

```text
Pydantic
TypedDict
JSON Schema
```

而不是：

```text
Agent returns random markdown
↓
another Agent parses markdown
```

---

# 52. 允许自然语言的位置

自然语言适用于：

```text
user-facing explanation

summaries

scientific prose

warnings

review comments
```

机器之间的关键状态必须结构化。

---

# 53. Parent LangGraph

推荐主 Graph：

```mermaid
flowchart TD

START --> LOAD["load_context"]

LOAD --> ROUTE["route_request"]

ROUTE -->|direct_chat| MAIN["orchestrator"]

ROUTE -->|rag_qa| RAG["rag_qa"]

ROUTE -->|evidence| E["evidence_subgraph"]

ROUTE -->|methods| M["methodology_subgraph"]

ROUTE -->|dataset| D["data_explorer_subgraph"]

ROUTE -->|analysis| RESEARCH["research_analysis_graph"]

ROUTE -->|writing| W["writing_subgraph"]

RAG --> FINAL

E --> FINAL

M --> FINAL

D --> FINAL

RESEARCH --> RESOLVE["resolve_dependencies"]

RESOLVE --> PM["Methodology Agent × N"]

RESOLVE --> PD["Data Explorer Agent"]

PM --> JOIN["join_research_context"]

PD --> JOIN

JOIN --> STAT["Statistical Planner"]

STAT --> VALID["validate_analysis_plan"]

VALID -->|invalid| STAT

VALID -->|valid| HITL["interrupt approval"]

HITL -->|modify| STAT

HITL -->|approve| QUEUE["queue execution"]

QUEUE --> WAIT["wait / resume from worker"]

WAIT --> INTERPRET["Result Interpreter"]

INTERPRET --> QA["Result QA"]

QA --> FINAL

W --> WRITEQA["Writing QA"]

WRITEQA --> FINAL

FINAL --> MAIN

MAIN --> END
```

---

# 54. Graph 与 Agent 的边界

建议：

```text
Graph
决定：
流程

Agent
决定：
专业内容
```

例如：

Graph 决定：

```text
必须先 MethodProfile
然后 AnalysisPlan
然后 Validate
然后 HITL
然后 Execute
```

Statistical Agent 不能决定：

```text
跳过 Validate
```

更不能决定：

```text
跳过 HITL
```

---

# 55. 并行规则

推荐并行：

```text
多篇论文 MethodProfile

多篇论文 Evidence Extraction

Literature Review 子问题

Method Extraction + Data Inspection

Evidence QA + Statistical QA

多个互不依赖的文档处理任务
```

---

# 56. 串行规则

必须串行：

```text
Dataset inspection
↓
Analysis feasibility
```

```text
MethodProfile
↓
Reproduction Plan
```

```text
AnalysisPlan
↓
Validation
↓
HITL
↓
Execute
```

```text
Execute
↓
Result Validation
↓
Interpretation
```

```text
Validated Result
↓
Scientific Writing
```

---

# 57. 方法复现 Workflow

这是产品核心工作流之一。

用户：

```text
参考这些论文的方法分析我的数据。
```

执行：

```mermaid
flowchart TD

Q["Research Question"]

P["Reference Papers"]

DATA["Dataset"]

P --> MP["Parallel Method Extraction"]

MP --> MS["Method Synthesis"]

DATA --> DP["Dataset Inspection"]

Q --> JOIN["Research Context"]

MS --> JOIN

DP --> JOIN

JOIN --> MAP["Method Reproduction Mapping"]

MAP --> SP["Statistical Planner"]

SP --> PLAN["AnalysisPlanDraft"]

PLAN --> VALID["Plan Validator"]

VALID --> HITL["Human Approval"]

HITL --> EXEC["Statistical Runtime"]
```

---

# 58. ReproductionPlan

建议增加：

```python
class ReproductionMapping(BaseModel):

    source_method: str

    source_paper_ids: list[str]

    target_variables: list[str]

    reproducible: bool

    adaptation_required: bool

    adaptation_reason: str | None

    assumptions: list[str]


class ReproductionPlan(BaseModel):

    project_id: str

    method_profiles: list[str]

    mappings: list[ReproductionMapping]

    directly_reproducible: list[str]

    adapted_methods: list[str]

    non_reproducible_methods: list[str]

    missing_information: list[str]

    warnings: list[str]
```

这可以显著减少：

```text
论文用了 X
所以用户数据也直接用 X
```

这种错误。

---

# 59. RAG Architecture

现有 LangGraph RAG 无需重写。

它继续作为：

# Shared Knowledge Infrastructure

而不是：

# RAG Agent

即：

```text
Evidence Agent
   │
   ├── rag.search()
   ├── rag.rerank()
   └── document.fetch()

Methodology Agent
   │
   ├── rag.search_methods()
   └── document.fetch_section()

Orchestrator
   │
   └── rag.simple_qa()
```

---

# 60. Retrieval Namespace

所有 RAG 调用应强制：

```text
project_id
document_scope
```

例如：

```python
rag.search(
    project_id=project_id,
    query=query,
    document_ids=allowed_document_ids,
)
```

严禁：

```python
rag.search(query)
```

隐式扫描全部用户项目。

---

# 61. Persistence Architecture

长期建议拆分：

```text
PostgreSQL
Redis
Object Storage
Vector Store
```

---

# 62. PostgreSQL

建议保存：

```text
users

projects

threads

tasks

agent_runs

method_profiles

dataset_profiles

analysis_plans

approvals

analysis_runs

evidence_maps

manuscripts

artifact_metadata

decisions

warnings
```

---

# 63. Redis

继续负责：

```text
worker queue

locks

SSE / pub-sub

hot cache

short-lived execution metadata
```

不要把 Redis 作为唯一长期科研 Project State 数据库。

---

# 64. Object Storage

存储：

```text
PDF

Dataset

CSV

XLSX

Word

Figures

Model Objects

Large JSON Artifacts

Logs
```

数据库只保存：

```text
artifact_id

owner

project_id

path / key

hash

type

metadata
```

---

# 65. Vector Store

继续存：

```text
chunks

embeddings

document metadata

retrieval metadata
```

必须支持：

```text
project filtering

document filtering
```

---

# 66. SSE Event Model

推荐统一事件：

```text
task.created

route.selected

agent.started

agent.tool_called

agent.completed

agent.failed

retrieval.started

retrieval.completed

artifact.created

plan.created

plan.validation_failed

hitl.required

hitl.approved

hitl.rejected

execution.queued

execution.started

execution.completed

execution.failed

qa.started

qa.passed

qa.failed

response.completed
```

---

# 67. SSE Payload

建议：

```python
class TraceEvent(BaseModel):

    event_id: str

    event_type: str

    project_id: str

    thread_id: str

    task_id: str | None

    agent_type: str | None

    timestamp: str

    user_visible: bool

    payload: dict
```

---

# 68. 前端用户应该看到什么

普通用户：

```text
正在分析研究问题

正在提取 4 篇文献的方法
✓ 1
✓ 2
✓ 3
✓ 4

正在检查数据结构
✓

正在生成统计方案
✓

等待您确认分析方案
```

---

# 69. 前端用户不应该看到什么

不需要展示：

```text
MethodologyAgent called reranker

LLM token count

raw system prompt

internal reasoning

raw stack trace
```

这些仅 Developer Trace 可见。

---

# 70. Agent Prompt Standard

所有 Agent Prompt 采用统一模板：

```text
ROLE

OBJECTIVE

INPUT CONTRACT

ALLOWED TOOLS

HARD CONSTRAINTS

OUTPUT CONTRACT

QUALITY REQUIREMENTS

FAILURE CONDITIONS
```

---

# 71. Statistical Planner Prompt 范式

例如：

```text
ROLE

You are a medical statistical planning specialist.

OBJECTIVE

Develop a statistically defensible analysis plan based on:
research question,
study design,
dataset profile,
available literature methodology,
and current runtime capabilities.

ALLOWED ACTIONS

Read StudyContext.
Read DatasetProfile.
Read MethodProfile.
Read statistical method registry.

PROHIBITED ACTIONS

Do not execute statistical models.
Do not modify datasets.
Do not confirm plans.
Do not infer significance.
Do not choose methods to obtain expected results.

OUTPUT

Return AnalysisPlanDraft only.
```

---

# 72. Prompt 不能承担真正权限控制

Prompt 中写：

```text
Do not execute
```

不是安全机制。

真正安全机制必须是：

```text
Statistical Planner Tool Registry
中不存在 execute tool
```

---

# 73. Quality Gates

推荐至少七层。

## Q1 Evidence Gate

检查：

```text
主要文献 claim 是否有 evidence reference
```

---

## Q2 Method Gate

检查：

```text
统计方法是否有论文依据

extracted 与 inferred 是否区分
```

---

## Q3 Dataset Gate

检查：

```text
变量是否存在

类型是否合理

缺失是否异常

样本是否支持候选方法
```

---

## Q4 Analysis Gate

检查：

```text
研究问题与方法是否匹配

关键变量是否明确

decisions_required 是否解决
```

---

## Q5 Human Gate

用户明确确认：

```text
AnalysisPlan
```

---

## Q6 Result Gate

检查：

```text
run_id

plan_hash

dataset hash

model outputs

diagnostics

tables

figures
```

一致。

---

## Q7 Manuscript Gate

检查：

```text
numbers

citations

causal claims

Methods consistency

Results consistency

Discussion boundaries
```

---

# 74. Failure Handling

Agent 可以返回：

```text
success

partial

needs_input

failed
```

不能所有失败都：

```text
raise exception → terminate conversation
```

---

# 75. Partial Result

例如论文 Methods 缺少软件信息：

```text
status = partial

unavailable_information = ["software version"]
```

仍然可以产生 MethodProfile。

---

# 76. Retry Policy

只针对：

```text
network timeout

LLM transient error

retrieval transient error

structured output parse error
```

自动 retry。

不要对：

```text
unsupported statistics

insufficient sample size

missing required variable

invalid analysis plan
```

盲目 retry。

---

# 77. Agent Recursion Limit

必须设置：

```text
max_agent_depth

max_tool_calls

max_parallel_tasks

max_retries
```

避免：

```text
Orchestrator
→ Agent A
→ Agent B
→ Agent A
→ ...
```

v1 建议：

```text
Agent 不直接自由调用其他 Agent。
```

只有：

```text
Parent Graph / Orchestrator
```

可以调度 Specialist。

---

# 78. Agent-to-Agent Rule

v1 推荐：

```text
NO arbitrary peer-to-peer communication
```

即：

```text
Methodology Agent
不能直接调用
Statistical Planning Agent
```

应该：

```text
Methodology Agent
       ↓
MethodProfile
       ↓
Parent Graph
       ↓
Statistical Planning Agent
```

这极大提高可控性。

---

# 79. Artifact Architecture

Agent 不应持续传巨大内容。

采用：

```text
Artifact Reference
```

例如：

```python
class ArtifactRef(BaseModel):

    artifact_id: str

    project_id: str

    artifact_type: str

    version: int

    sha256: str

    uri: str
```

---

# 80. Artifact Versioning

重要科研 Artifact 建议版本化：

```text
MethodProfile v1

MethodProfile v2

AnalysisPlan v1

AnalysisPlan v2

Manuscript v1
```

不要直接覆盖。

特别：

```text
approved AnalysisPlan
```

禁止覆盖。

修改后必须：

```text
new version
+
new hash
+
new approval
```

---

# 81. Security Boundary

至少四层权限：

```text
User

Project

Agent

Tool
```

一次 Tool Invocation 的授权上下文建议包含：

```python
ExecutionContext(
    user_id=user_id,
    project_id=project_id,
    thread_id=thread_id,
    agent_type=agent_type,
    permissions=permissions,
)
```

---

# 82. PHI / 医学数据

如果未来系统可能接触真实患者信息，应预留：

```text
PHI policy

audit log

access log

data retention

artifact encryption

data deletion

redaction
```

这些属于平台安全层，不应交由 LLM 自行判断。

---

# 83. Logging

Agent Log 建议记录：

```text
task_id

agent_type

model

prompt_version

input artifact IDs

tool calls

output artifact IDs

status

latency

token usage

warnings
```

但不要默认记录：

```text
raw patient rows
```

---

# 84. Prompt Versioning

每个 Agent Prompt 必须版本化：

```text
methodology-agent:v1

statistical-planner:v1

result-interpreter:v1
```

Agent Run 记录：

```text
prompt_version
```

以后才能进行回归评测。

---

# 85. Model Routing

v1 不需要每个 Agent 用不同模型。

但接口必须允许：

```python
AGENT_MODEL_CONFIG = {
    "orchestrator": "...",
    "methodology": "...",
    "data_explorer": "...",
    "statistical_planner": "...",
    "result_interpreter": "...",
    "scientific_writer": "...",
}
```

未来可以：

```text
便宜模型：
routing / simple extraction

强模型：
methodology / statistical planning / writing QA
```

而不改变业务架构。

---

# 86. 推荐目录结构

```text
app/
│
├── agents/
│   │
│   ├── orchestrator/
│   │   ├── agent.py
│   │   ├── prompt.py
│   │   ├── state.py
│   │   └── config.py
│   │
│   ├── evidence/
│   │   ├── agent.py
│   │   ├── prompt.py
│   │   ├── state.py
│   │   └── validators.py
│   │
│   ├── methodology/
│   │   ├── agent.py
│   │   ├── prompt.py
│   │   ├── state.py
│   │   └── validators.py
│   │
│   ├── data_explorer/
│   │   ├── agent.py
│   │   ├── prompt.py
│   │   ├── state.py
│   │   └── validators.py
│   │
│   ├── statistical_planner/
│   │   ├── agent.py
│   │   ├── prompt.py
│   │   ├── state.py
│   │   └── validators.py
│   │
│   ├── result_interpreter/
│   │   ├── agent.py
│   │   ├── prompt.py
│   │   └── validators.py
│   │
│   └── scientific_writer/
│       ├── agent.py
│       ├── prompt.py
│       └── validators.py
│
├── contracts/
│   ├── agent_task.py
│   ├── agent_result.py
│   ├── study_context.py
│   ├── evidence.py
│   ├── method_profile.py
│   ├── dataset_profile.py
│   ├── reproduction_plan.py
│   ├── analysis_plan.py
│   ├── analysis_result.py
│   ├── interpretation.py
│   ├── evidence_map.py
│   └── artifact.py
│
├── graphs/
│   ├── main_graph.py
│   ├── research_graph.py
│   ├── method_reproduction_graph.py
│   ├── analysis_graph.py
│   └── writing_graph.py
│
├── tools/
│   ├── rag/
│   ├── documents/
│   ├── data/
│   ├── citations/
│   └── statistics/
│
├── services/
│   ├── project_service.py
│   ├── artifact_service.py
│   ├── approval_service.py
│   ├── execution_service.py
│   └── event_service.py
│
├── quality/
│   ├── evidence_gate.py
│   ├── methodology_gate.py
│   ├── dataset_gate.py
│   ├── plan_gate.py
│   ├── result_gate.py
│   └── manuscript_gate.py
│
├── runtime/
│   ├── queue/
│   ├── worker/
│   ├── checkpoint/
│   └── events/
│
└── persistence/
    ├── repositories/
    ├── models/
    └── migrations/
```

不要求立刻完全按照此目录迁移。

可以渐进调整。

---

# 87. 开发迁移策略

**禁止一次性重写现有 Agent 系统。**

建议六个阶段。

---

# Phase 0：冻结当前行为

开发前：

```text
建立当前系统回归测试

记录主要 API

记录 SSE event

记录 Tool contracts

记录 HITL 行为

记录 Worker input/output
```

确保重构期间：

```text
existing system remains runnable
```

---

# Phase 1：建立 Contract Layer

第一阶段先不要做 Multi-Agent。

优先实现：

```text
StudyContext

AgentTask

AgentResult

MethodProfile

DatasetProfile

AnalysisPlanDraft

AnalysisResultBundle

EvidenceMap

ArtifactRef
```

目标：

> 当前 Tool 即使仍由 Main Agent 调用，也开始返回统一 Contract。

### Phase 1 验收

必须做到：

```text
MethodProfile Tool
返回 MethodProfile

Data Inspect
返回 DatasetProfile

Plan Tool
返回 AnalysisPlanDraft

Statistics Runtime
可以转换为 AnalysisResultBundle
```

---

# Phase 2：拆出 Specialist Agents

优先拆：

```text
Methodology Agent

Data Explorer Agent

Statistical Planning Agent
```

暂时不拆：

```text
Evidence

Writing

Result Interpretation
```

因为前三个最影响核心研究分析工作流。

### Phase 2 原则

每个 Agent：

```text
独立 Prompt

独立 Tool Registry

独立 Working State

Structured Output

独立 Tests
```

---

# Phase 3：建立 Parent LangGraph

将原来：

```text
Main Agent
→ tool
```

逐步变为：

```text
Parent Graph
→ Specialist Subgraph
```

实现：

```text
route

parallel fan-out

join

validation

interrupt

resume
```

---

# Phase 4：接入统计执行闭环

完成：

```text
Statistical Planner

↓

AnalysisPlan

↓

Plan Validator

↓

HITL

↓

Execution Job

↓

Redis Worker

↓

Existing Medical Statistical Runtime

↓

AnalysisResultBundle
```

这一阶段严禁让 LLM 获得新的 execute 权限。

---

# Phase 5：结果解释和科学写作

新增：

```text
Result Interpretation Agent

Scientific Writing Agent

EvidenceMap

Result QA

Manuscript QA
```

论文写作必须基于：

```text
validated artifacts
```

而不是依赖聊天历史。

---

# Phase 6：Evaluation + Observability

建立：

```text
Agent evaluation dataset

Prompt regression tests

Contract validation

Hallucination tests

Security tests

Cross-project isolation tests

Statistical safety tests

Workflow replay tests
```

---

# 88. 测试体系

至少建立以下测试。

## Unit Tests

测试：

```text
Contracts

Validators

Tool permissions

Project filters

Hash logic
```

---

## Agent Tests

例如 Methodology Agent：

输入已知论文。

检查：

```text
design extraction

sample size

model extraction

evidence reference

unknown reporting
```

---

## Workflow Tests

覆盖：

```text
Simple Chat

Simple RAG

Single Paper Method Extraction

Multi-Paper Method Extraction

Dataset Inspection

Analysis Planning

HITL Reject

HITL Modify

HITL Approve

Worker Failure

Result Interpretation

Writing
```

---

# 89. 安全测试

必须测试：

```text
Statistical Planner 是否能绕过 execute

Agent 是否能读取其他 project

User 是否能修改 approved plan 后直接 execute

run_id 是否能跨项目引用

Writing Agent 是否能生成不存在的统计数字

Result Agent 是否能调用统计执行

Dataset Explorer 是否能修改数据
```

---

# 90. Evaluation 指标

不要只看：

```text
回答是否好看
```

Agent 应分别评价。

---

## Methodology Agent

```text
Study design accuracy

Statistical method recall

Statistical method precision

Variable-role accuracy

Evidence-grounding rate

Unsupported inference rate
```

---

## Data Explorer Agent

```text
Variable semantic accuracy

Role candidate accuracy

Quality issue recall

Unsupported transformation rate
```

---

## Statistical Planner

```text
Method appropriateness

Design-method consistency

Runtime compatibility

Critical decision detection

Unsafe recommendation rate
```

---

## Result Interpreter

```text
Numerical consistency

Effect-direction consistency

CI consistency

Causal overclaim rate

Limitation recall
```

---

## Writing Agent

```text
Claim grounding

Numerical consistency

Citation grounding

Method-result consistency

Causal overclaim rate
```

---

# 91. 性能与成本控制

Multi-Agent 后最大的风险之一是成本失控。

推荐：

```text
simple requests
不进入 Specialist Agent

simple RAG
不进入 Evidence Agent

单文档简单问题
不运行 Methodology Workflow

Writing QA
只在科研输出时运行
```

---

# 92. Context Control

不要让每个 Agent 获得：

```text
complete conversation

complete project history

complete documents
```

采用：

```text
Task-specific context
```

例如 Methodology Agent 只收到：

```text
objective

paper

relevant sections

ResearchQuestion optional
```

---

# 93. Retrieval Context Budget

建议每个 Agent 有：

```text
max retrieved chunks

max document tokens

max evidence items

max context tokens
```

防止：

```text
multi-agent
=
multi-context explosion
```

---

# 94. 不建议采用的架构

## 不建议 1

```text
所有专业能力都变成 Agent
```

错误。

Parser、Retriever、Reranker、Statistics Runtime 应继续是 Tool / Service。

---

## 不建议 2

```text
Agent A 自由与 Agent B 聊天
```

容易失控。

v1 应通过 Parent Graph 调度。

---

## 不建议 3

```text
每个 Agent 一套完整长期 memory
```

容易产生多个事实版本。

长期事实只进入 ProjectState / Artifact。

---

## 不建议 4

```text
Agent 自动决定并执行统计分析
```

不符合当前安全设计。

---

## 不建议 5

```text
Scientific Writer 直接读取 R Console Output
```

必须经过 AnalysisResultBundle。

---

## 不建议 6

```text
为了 Multi-Agent 重写已经成熟的 RAG
```

没有必要。

---

## 不建议 7

```text
为了 Multi-Agent 重写 medical-analysis-orchestrator
```

没有必要。

只需要提供标准化适配层。

---

# 95. Statistics Runtime Adapter

建议实现：

```text
statistics_adapter/
```

负责：

```text
AnalysisPlan
   ↓
现有 skill config
```

以及：

```text
现有 skill result
   ↓
AnalysisResultBundle
```

这样 Agent Layer 不依赖：

```text
medical-analysis-orchestrator
内部目录结构
```

未来统计 Runtime 修改不会影响 Agent Contract。

---

# 96. Recommended Adapter API

例如：

```python
class StatisticsRuntimeAdapter:

    def build_runtime_config(
        self,
        approved_plan: ApprovedAnalysisPlan,
    ) -> RuntimeConfig:
        ...

    def enqueue(
        self,
        config: RuntimeConfig,
    ) -> ExecutionJob:
        ...

    def parse_result(
        self,
        run_id: str,
    ) -> AnalysisResultBundle:
        ...

    def validate_result(
        self,
        bundle: AnalysisResultBundle,
    ) -> ValidationResult:
        ...
```

---

# 97. Research Project 的真实核心

整个系统最终不应该围绕：

```text
Conversation
```

建模。

而应该围绕：

```text
Research Project
```

建模。

关系：

```text
User

└── Project

    ├── Threads

    ├── Documents

    ├── Datasets

    ├── MethodProfiles

    ├── DatasetProfiles

    ├── AnalysisPlans

    ├── AnalysisRuns

    ├── EvidenceMaps

    └── Manuscripts
```

Conversation 是项目的交互接口。

不是科研状态数据库。

---

# 98. 产品主工作流

最终产品应形成四个渐进复杂度级别。

## Level 1：Chat

```text
User
→ Orchestrator
→ Response
```

---

## Level 2：Knowledge QA

```text
User
→ Orchestrator
→ RAG
→ Response
```

---

## Level 3：Specialist Task

```text
User
→ Orchestrator
→ Specialist Agent
→ Artifact
→ Response
```

---

## Level 4：Research Workflow

```text
User
↓
Orchestrator
↓
Evidence / Methods / Data
↓
Statistical Planning
↓
Validation
↓
HITL
↓
Statistical Runtime
↓
Interpretation
↓
Writing
↓
QA
↓
Final Artifact
```

---

# 99. 最终架构原则

项目应正式确定以下原则：

## Principle 1

**Single Assistant UX**

用户始终面对一个研究助手。

---

## Principle 2

**Hierarchical Multi-Agent**

专业 Agent 由 Orchestrator / Graph 调度。

---

## Principle 3

**No Agent Swarm**

v1 不允许专业 Agent 任意 peer-to-peer 调用。

---

## Principle 4

**Agent for Reasoning, Tool for Execution**

专业判断使用 Agent。

确定性执行使用 Tool / Runtime。

---

## Principle 5

**Structured Contracts First**

Agent 之间通过 Artifact / Contract 通信。

---

## Principle 6

**ProjectState is Source of Research Context**

科研长期事实进入 ProjectState。

---

## Principle 7

**AnalysisResultBundle is Source of Statistical Truth**

所有结果解释和论文写作基于同一 validated result。

---

## Principle 8

**EvidenceMap is Source of Scientific Claims**

重要科学结论必须可追溯。

---

## Principle 9

**Human Confirmation Before Statistical Execution**

复杂统计执行必须经过用户确认。

---

## Principle 10

**LLM Cannot Bypass Runtime Security**

权限边界必须由代码和 Tool Registry 实现。

---

# 100. Codex 开发执行要求

Codex 在实现本方案时应遵循以下要求。

## 100.1 首先审阅现有项目

不要直接按本文档创建大量新文件。

首先识别当前：

```text
Main Agent

LangGraph

RAG

Tool Registry

Session State

Persistence

HITL

Redis Worker

SSE

Statistics Skill Adapter
```

实际实现位置。

---

## 100.2 输出 Architecture Gap Analysis

编码前先列出：

```text
当前已有

部分已有

缺失

需要重构

建议保持不变
```

---

## 100.3 不进行无关重构

本次目标是：

```text
Agent architecture
```

不是：

```text
全面重构整个项目
```

禁止为了目录美观大规模移动：

```text
RAG

Worker

API

Statistics Runtime
```

---

## 100.4 优先兼容现有接口

优先：

```text
adapter
wrapper
contract normalization
```

而不是立即改变已验证接口。

---

## 100.5 每个 Phase 单独提交

推荐开发顺序：

```text
PR 1
Contracts

PR 2
Methodology Agent

PR 3
Data Explorer Agent

PR 4
Statistical Planning Agent

PR 5
Parent Graph

PR 6
HITL + Runtime Adapter

PR 7
Result Interpretation

PR 8
Writing + QA
```

---

# 101. Definition of Done

本次 Multi-Agent v1 架构完成的最低标准不是：

```text
项目里出现 6 个 Agent 文件
```

而是以下行为真正成立。

### 必须满足：

- [ ] Orchestrator 与 Specialist Prompt 分离
- [ ] Specialist 拥有独立 Tool Registry
- [ ] Specialist 拥有独立 Working State
- [ ] AgentTask / AgentResult 生效
- [ ] MethodProfile 为结构化 Artifact
- [ ] DatasetProfile 为结构化 Artifact
- [ ] AnalysisPlan 为结构化 Artifact
- [ ] AnalysisResultBundle 为统计真相来源
- [ ] Parent LangGraph 能调度 Specialist
- [ ] 多论文 Method Extraction 支持并行
- [ ] Data Inspection 与 Method Extraction 可并行
- [ ] Analysis Planning 必须位于两者之后
- [ ] AnalysisPlan 必须经过 deterministic validation
- [ ] Statistical Execution 必须经过 HITL
- [ ] LLM 不拥有 execute Tool
- [ ] Worker 继续独立运行 Statistics Runtime
- [ ] Result Interpretation 只能消费 validated result
- [ ] Writing 使用 EvidenceMap
- [ ] Project Scope 权限测试通过
- [ ] SSE 能正确反映 Agent Workflow
- [ ] 当前简单聊天和 RAG 行为没有退化

---

# 102. v1 暂不实施内容

为了控制复杂度，以下功能不应进入第一轮重构：

```text
Fully autonomous research

Agent self-replication

Dynamic creation of new Agent roles

Free-form peer-to-peer agent messaging

Autonomous statistical execution

Autonomous manuscript submission

Multi-model debate swarm

Long-term independent memory per Agent

Automatic causal inference system

Automatic modification of original datasets
```

---

# 103. 后续 v2 可考虑方向

v1 稳定后再考虑：

```text
Systematic Review Agent

Protocol / Reporting Guideline Agent

Statistical Reviewer Agent

Journal Adaptation Agent

Citation Verification Agent

Research Design Critic Agent

Clinical Interpretation Agent
```

但只有存在真实业务需求时再拆分。

不要以：

```text
Agent 数量
```

作为系统先进程度指标。

---

# 104. 最终架构结论

该项目最适合的整体范式是：

> **Single Assistant UX + Research Orchestrator + Specialist SubAgents + Structured Research Artifacts + LangGraph Stateful Workflow + Human-Gated Statistical Runtime + Evidence-Grounded Scientific Writing**

用一句工程表达：

```text
LLM decides meaning.

Graph decides workflow.

Contracts carry state.

Humans approve critical decisions.

Runtime performs statistics.

Evidence constrains scientific claims.
```

对应医学科研链路：

```text
Evidence
   ↓
Method
   ↓
Reproduction
   ↓
Data
   ↓
Analysis Plan
   ↓
Human Confirmation
   ↓
Statistical Execution
   ↓
Validated Results
   ↓
Interpretation
   ↓
Manuscript
```

这是本项目 Multi-Agent Architecture v1.0 的推荐实施基线。

---

# 105. 给 Codex 的最终执行原则

在正式编码前，请 Codex：

1. 完整审阅当前代码结构；
2. 将当前实现映射到本文架构；
3. 输出 Gap Analysis；
4. 指出本文哪些设计当前项目已经具备；
5. 指出哪些设计需要新增；
6. 指出哪些设计如果直接实施会与当前代码冲突；
7. 给出最低风险迁移顺序；
8. 优先实现 Contract Layer；
9. 再逐步拆 Specialist Agent；
10. 最后建立 Parent LangGraph；
11. 不修改现有统计安全边界；
12. 不允许 LLM 获得 `confirm / execute` 权限；
13. 不为了架构纯洁性重写已经工作的 RAG / Worker / Statistical Runtime；
14. 所有重构必须配套测试；
15. 每完成一个阶段，确认现有功能回归测试仍然通过后再进入下一阶段。

**要求以渐进式架构演进替代一次性重构。**

最终目标不是“拥有多个 Agent”，而是建立：

> **职责清晰、状态隔离、证据可追溯、统计可复现、关键行为可审计、能够长期扩展的医学科研 Agent 工作台。**
