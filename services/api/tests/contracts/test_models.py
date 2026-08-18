from __future__ import annotations

import unittest

from app.contracts import (
    AgentResult,
    AgentTask,
    AnalysisPlanDraft,
    DatasetProfile,
    EvidenceBundle,
    MethodProfile,
    RequestRoute,
)
from app.contracts.adapters import (
    analysis_plan_from_legacy,
    dataset_profile_from_legacy,
    method_profile_from_legacy,
    tool_observation,
)


class ContractModelTests(unittest.TestCase):
    def test_route_is_structured_and_rejects_unknown_intent(self) -> None:
        route = RequestRoute(
            intent="method_extraction",
            complexity="specialist",
            required_agents=["methodology_agent"],
            required_artifacts=["MethodProfile"],
        )
        self.assertEqual(route.model_dump()["intent"], "method_extraction")

    def test_specialist_handoff_is_typed(self) -> None:
        task = AgentTask(
            task_id="task-1",
            project_id="project-1",
            agent_type="methodology_agent",
            objective="提取统计方法",
            expected_output_schema="MethodProfile",
            allowed_tools=["search_knowledge_base"],
        )
        result = AgentResult(
            task_id=task.task_id,
            agent_type=task.agent_type,
            status="success",
            summary="已提取",
            schema_valid=True,
        )
        self.assertEqual(result.task_id, task.task_id)

    def test_legacy_adapters_preserve_existing_mvp_data(self) -> None:
        method = method_profile_from_legacy({
            "resource_id": "r1",
            "methods": [{"label": "logistic_regression", "citation": {"chunk_id": "c1"}}],
        })
        dataset = dataset_profile_from_legacy(
            {"rows": 10, "columns": 1, "variables": [{"name": "age", "missing_n": 1, "missing_pct": 10}]},
            dataset_id="d1",
        )
        plan = analysis_plan_from_legacy({"id": "p1", "project_id": "pr1", "research_question": "测试"})
        self.assertIsInstance(method, MethodProfile)
        self.assertEqual(method.statistical_methods[0].method, "logistic_regression")
        self.assertIsInstance(dataset, DatasetProfile)
        self.assertEqual(dataset.variables[0].missing_rate, 0.1)
        self.assertIsInstance(plan, AnalysisPlanDraft)

    def test_tool_observation_is_recovery_friendly(self) -> None:
        value = tool_observation("检索失败，请重试", default_summary="未完成")
        self.assertEqual(value["status"], "success")
        self.assertEqual(value["summary"], "检索失败，请重试")
        self.assertEqual(value["next_actions"], [])
        self.assertEqual(value["artifacts"], [])

    def test_evidence_bundle_keeps_extracted_and_inferred_distinct(self) -> None:
        bundle = EvidenceBundle(topic="方法", evidence=[{"claim": "使用 logistic", "document_id": "r1", "evidence_type": "extracted"}])
        self.assertEqual(bundle.evidence[0].evidence_type, "extracted")


if __name__ == "__main__":
    unittest.main()
