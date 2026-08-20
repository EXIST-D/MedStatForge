"""Acceptance tests for the durable, tool-using research conversation agent."""
from __future__ import annotations

import json
import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.agent_runtime import stream_reply
from app.rag_orchestrator import build_rag_orchestration_graph


class ResearchAgentUpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self.project = self.client.post("/api/projects", json={"name": "Agent session study"}).json()

    def test_session_persists_messages_title_and_research_memory(self) -> None:
        created = self.client.post(
            f"/api/projects/{self.project['id']}/sessions",
            json={"message": "我想研究年龄与术后感染的关系，请先参考文献方法。"},
        )
        self.assertEqual(created.status_code, 201)
        session = created.json()
        self.assertTrue(session["id"])
        self.assertTrue(session["title"])

        sent = self.client.post(
            f"/api/projects/{self.project['id']}/sessions/{session['id']}/messages",
            json={"message": "研究对象是成年住院患者，请记住这个范围。"},
        )
        detail = self.client.get(f"/api/projects/{self.project['id']}/sessions/{session['id']}")

        self.assertEqual(sent.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()["messages"]), 4)
        self.assertIn("成年住院患者", detail.json()["persistent_note"])

    def test_stream_emits_tool_trace_and_hitl_events_for_knowledge_question(self) -> None:
        session = self.client.post(
            f"/api/projects/{self.project['id']}/sessions",
            json={"title": "证据检索"},
        ).json()
        with self.client.stream(
            "POST",
            f"/api/projects/{self.project['id']}/sessions/{session['id']}/chat/stream",
            json={"message": "请检索当前文献中的统计学方法。"},
        ) as response:
            body = "".join(response.iter_text())

        self.assertEqual(response.status_code, 200)
        self.assertIn('"type": "tool_call"', body)
        self.assertIn('"type": "trace"', body)
        self.assertIn('"type": "hitl_request"', body)
        self.assertIn("[DONE]", body)

    def test_agent_execution_request_stays_at_human_confirmation_gate(self) -> None:
        session = self.client.post(f"/api/projects/{self.project['id']}/sessions", json={}).json()
        response = self.client.post(
            f"/api/projects/{self.project['id']}/sessions/{session['id']}/messages",
            json={"message": "请直接执行 logistic regression 并生成结果。"},
        )

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertIn("确认", payload["message"])
        self.assertNotIn("execute_analysis", payload["tool_calls"])

    def test_specialist_tool_contracts_are_exposed_without_confirmation_or_execution(self) -> None:
        response = self.client.get(f"/api/projects/{self.project['id']}/agent/tools")
        names = {item["name"] for item in response.json()["tools"]}

        self.assertTrue({"search_knowledge_base", "inspect_dataset", "summarize_statistical_methods", "create_analysis_plan_draft", "explain_analysis_results"}.issubset(names))
        self.assertNotIn("confirm_plan", names)
        self.assertNotIn("execute_analysis", names)

    def test_stream_contract_starts_with_a_live_rag_step_and_finishes(self) -> None:
        # The production path is the request-owned SSE stream, not the former
        # wrapper graph that buffered events until the Agent had finished.
        events = list(stream_reply(
            self.project["id"],
            "请直接执行 logistic regression。",
            [],
            "",
            [],
        ))

        self.assertEqual(events[0]["type"], "task_created")
        self.assertEqual(events[1]["type"], "route_selected")
        self.assertEqual(events[2]["type"], "agent_started")
        opening = next(event for event in events if event["type"] == "rag_step")
        self.assertEqual(opening["step"]["label"], "请求已接收，正在准备回答")
        self.assertTrue(any(event["type"] == "content" for event in events))
        self.assertEqual(events[-2]["type"], "agent_completed")
        self.assertEqual(events[-1]["type"], "done")

    def test_complex_rag_uses_a_langgraph_orchestration_graph(self) -> None:
        graph = build_rag_orchestration_graph()

        self.assertIn("classify_complexity", graph.get_graph().nodes)
        self.assertIn("parallel_sub_agents", graph.get_graph().nodes)
        self.assertIn("evidence_grade", graph.get_graph().nodes)
        self.assertIn("finalize", graph.get_graph().nodes)


if __name__ == "__main__":
    unittest.main()
