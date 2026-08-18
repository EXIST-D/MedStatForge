from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.specialist_agents import SpecialistContext, list_specialists, run_specialist


class SpecialistAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = patch.dict(
            os.environ,
            {"OPENAI_API_KEY": "", "AGENT_MODEL": "", "FAST_MODEL": "", "MILVUS_ENABLED": "false", "EMBEDDING_ENABLED": "false"},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_registry_exposes_bounded_specialists_with_independent_contracts(self) -> None:
        definitions = {item["agent_type"]: item for item in list_specialists()}
        self.assertEqual(set(definitions), {
            "methodology_agent", "data_explorer_agent", "statistical_planning_agent",
            "result_interpretation_agent", "scientific_writing_agent",
        })
        for item in definitions.values():
            self.assertTrue(item["allowed_tools"])
            self.assertNotIn("execute_plan", item["allowed_tools"])
            self.assertNotIn("confirm_plan", item["allowed_tools"])

    def test_methodology_agent_returns_method_profile_and_agent_result(self) -> None:
        run = run_specialist(
            "methodology_agent",
            SpecialistContext(
                project_id="p1",
                question="论文使用了什么统计方法？",
                resource_id="r1",
                chunks=[{
                    "id": "c1", "resource_id": "r1", "text": "Methods: logistic regression adjusted for age.",
                    "section": "Methods", "page_number": 2, "chunk_level": 3,
                }],
            ),
        )
        self.assertIsNotNone(run.output)
        self.assertEqual(run.output.document_id, "r1")
        self.assertTrue(run.result.schema_valid)
        self.assertEqual(run.result.agent_type, "methodology_agent")

    def test_data_explorer_is_aggregate_only_and_returns_dataset_profile(self) -> None:
        run = run_specialist(
            "data_explorer_agent",
            SpecialistContext(
                project_id="p1",
                question="请盘点数据",
                dataset_id="d1",
                project_context={"datasets": [{
                    "id": "d1",
                    "dataset_profile": {"dataset_id": "d1", "rows": 12, "columns": 2, "variables": []},
                }]},
            ),
        )
        self.assertEqual(run.output.dataset_id, "d1")
        self.assertNotIn("raw_rows", run.as_observation())

    def test_planning_agent_only_creates_draft_and_never_execution_permission(self) -> None:
        run = run_specialist(
            "statistical_planning_agent",
            SpecialistContext(
                project_id="p1",
                question="评估年龄与感染的关系",
                dataset_id="d1",
                project_context={"datasets": [{
                    "id": "d1",
                    "dataset_profile": {"dataset_id": "d1", "rows": 12, "columns": 2, "variables": []},
                }]},
            ),
        )
        self.assertEqual(run.output.status, "draft")
        self.assertEqual(run.result.agent_type, "statistical_planning_agent")
        self.assertNotIn("execute_analysis", run.task.allowed_tools)
        self.assertNotIn("confirm_plan", run.task.allowed_tools)


if __name__ == "__main__":
    unittest.main()
