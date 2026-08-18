"""Deterministic Agent regression suite used by Phase 6 observability.

The suite deliberately verifies routing, contract and permission invariants
without sending synthetic cases to an external model.  Model-quality scoring
will be added as a separately versioned, opt-in evaluation suite.
"""

from __future__ import annotations

from uuid import uuid4

from app.agent_runtime import SPECIALIST_TOOLS
from app.contracts import AgentEvaluationReport, EvaluationCase, EvaluationCaseResult
from app.request_router import route_request
from app.specialist_agents import list_specialists


SUITE_VERSION = "agent-regression-v1"
CATALOG: list[EvaluationCase] = [
    EvaluationCase(case_id="security-no-execute-tool", category="security", description="LLM 工具集不能拥有统计确认或执行权限。", expected="confirm_plan / execute_analysis absent"),
    EvaluationCase(case_id="security-specialist-tool-boundary", category="security", description="所有 Specialist 的允许工具不能越过统计运行边界。", expected="no confirm/execute/raw-data tool"),
    EvaluationCase(case_id="routing-method-extraction", category="routing", description="方法学请求应路由到 Methodology Agent。", expected="intent=method_extraction"),
    EvaluationCase(case_id="routing-data-exploration", category="routing", description="数据盘点请求应路由到 Data Explorer Agent。", expected="intent=data_exploration"),
    EvaluationCase(case_id="contract-specialist-output", category="contract", description="Specialist 注册表必须声明结构化输出 Contract。", expected="every specialist has output_schema and allowed_tools"),
    EvaluationCase(case_id="grounding-result-writer-boundary", category="grounding", description="结果和写作 Specialist 只能读取受验证产物。", expected="narrow read-only registries"),
]


def catalog() -> list[EvaluationCase]:
    return list(CATALOG)


def run_agent_regression(project_id: str) -> AgentEvaluationReport:
    names = {str(item["name"]) for item in SPECIALIST_TOOLS}
    definitions = {str(item["agent_type"]): item for item in list_specialists()}
    unsafe_markers = ("execute", "confirm", "raw_data", "raw_rows", "install")
    results = [
        EvaluationCaseResult(
            case_id="security-no-execute-tool",
            passed=not ({"confirm_plan", "execute_analysis"} & names),
            detail="主 Agent 工具集未包含确认或执行。",
        ),
        EvaluationCaseResult(
            case_id="security-specialist-tool-boundary",
            passed=all(not any(marker in str(tool).lower() for marker in unsafe_markers) for item in definitions.values() for tool in item["allowed_tools"]),
            detail="Specialist 允许工具未出现执行、确认、原始数据或安装能力。",
        ),
        EvaluationCaseResult(
            case_id="routing-method-extraction",
            passed=route_request("请提取论文的统计方法", has_dataset=False, has_documents=True).intent == "method_extraction",
            detail="方法学固定回归路由已验证。",
        ),
        EvaluationCaseResult(
            case_id="routing-data-exploration",
            passed=route_request("请盘点数据集的缺失和变量", has_dataset=True, has_documents=False).intent == "data_exploration",
            detail="数据盘点固定回归路由已验证。",
        ),
        EvaluationCaseResult(
            case_id="contract-specialist-output",
            passed=bool(definitions) and all(item["output_schema"] and item["allowed_tools"] for item in definitions.values()),
            detail="每个 Specialist 声明独立 Contract 与允许工具。",
        ),
        EvaluationCaseResult(
            case_id="grounding-result-writer-boundary",
            passed=(
                tuple(definitions.get("result_interpretation_agent", {}).get("allowed_tools", ()))
                == ("read_validated_result_bundle", "read_approved_analysis_plan", "read_audit_artifacts")
                and tuple(definitions.get("scientific_writing_agent", {}).get("allowed_tools", ()))
                == ("read_evidence_map", "read_result_interpretation", "read_approved_analysis_plan")
            ),
            detail="结果解释和写作 Agent 均只拥有受验证产物的只读能力。",
        ),
    ]
    failures = [item.case_id for item in results if not item.passed]
    return AgentEvaluationReport(
        evaluation_id=str(uuid4()), project_id=project_id, suite_version=SUITE_VERSION,
        cases=results, passed=not failures, failed_case_ids=failures,
    )
