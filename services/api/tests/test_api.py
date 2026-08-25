import unittest
import os
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app, storage_root
from app.milvus_store import milvus_id


class ApiFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def confirm_after_review(self, project_id: str, plan_id: str):
        packet = self.client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")
        self.assertEqual(packet.status_code, 200)
        return self.client.post(
            f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
            json={
                "reviewed_by": "local-researcher",
                "review_packet_hash": packet.json()["review_packet_hash"],
                "acknowledged_sections": ["data_scope", "methods", "risks"],
            },
        )

    def test_health_reports_service_identity(self) -> None:
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"service": "medstatforge-api", "status": "ok"})

    def test_milvus_primary_key_is_stable_signed_int64(self) -> None:
        key = milvus_id("8c3704d5-0a92-4705-9cf9-649f20f7bf5d")
        self.assertEqual(key, milvus_id("8c3704d5-0a92-4705-9cf9-649f20f7bf5d"))
        self.assertGreaterEqual(key, 0)
        self.assertLess(key, 2 ** 63)

    def test_project_to_confirmed_run_flow(self) -> None:
        project = self.client.post("/api/projects", json={"name": "Diabetes cohort"})
        self.assertEqual(project.status_code, 201)
        project_id = project.json()["id"]

        resource = self.client.post(
            f"/api/projects/{project_id}/resources/text",
            json={
                "name": "reference-methods.txt",
                "resource_type": "paper",
                "content": "Methods: We fitted multivariable logistic regression adjusted for age and sex.",
            },
        )
        self.assertEqual(resource.status_code, 201)

        search = self.client.get(
            f"/api/projects/{project_id}/knowledge/search",
            params={"q": "logistic regression"},
        )
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.json()["results"][0]["resource_name"], "reference-methods.txt")
        self.assertIn(search.json()["retrieval_mode"], {"hybrid", "lexical_fallback"})

        dataset = self.client.post(
            f"/api/projects/{project_id}/datasets/csv",
            json={"name": "cohort.csv", "content": "id,age,outcome\n1,44,0\n2,58,1\n"},
        ).json()
        plan = self.client.post(
            f"/api/projects/{project_id}/plans",
            json={
                "research_question": "Which factors are associated with diabetes?",
                "dataset_id": dataset["id"],
                "config": {"analysis_plan": {
                    "plan_id": "ignored", "project_id": project_id,
                    "research_question": "Which factors are associated with diabetes?",
                    "dataset_id": dataset["id"], "primary_outcomes": ["outcome"],
                    "analysis_steps": [{"step_id": "main", "method": "logistic-regression", "outcome": ["outcome"]}],
                    "missing_data_strategy": "complete-case analysis",
                }},
            },
        )
        self.assertEqual(plan.status_code, 201)

        confirmed = self.confirm_after_review(project_id, plan.json()["id"])
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["status"], "confirmed")

        run = self.client.post(f"/api/plans/{plan.json()['id']}/runs")
        self.assertEqual(run.status_code, 202)
        self.assertEqual(run.json()["status"], "queued")

    def test_csv_inspection_returns_aggregate_profile_without_rows(self) -> None:
        project = self.client.post("/api/projects", json={"name": "Inspection"})
        project_id = project.json()["id"]

        response = self.client.post(
            f"/api/projects/{project_id}/datasets/csv",
            json={
                "name": "cohort.csv",
                "content": "id,age,outcome\n1,32,0\n2,,1\n3,44,1\n",
            },
        )

        self.assertEqual(response.status_code, 201)
        profile = response.json()["profile"]
        self.assertEqual(profile["rows"], 3)
        self.assertEqual(profile["columns"], 3)
        self.assertEqual(profile["variables"][1]["missing_n"], 1)
        self.assertNotIn("values", profile)

    def test_uploaded_text_resource_is_saved_inside_project_storage(self) -> None:
        project = self.client.post("/api/projects", json={"name": "File storage"})
        project_id = project.json()["id"]
        response = self.client.post(
            f"/api/projects/{project_id}/resources/upload?resource_type=paper",
            files={"file": ("methods.txt", b"Methods: Cox proportional hazards model.", "text/plain")},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["name"], "methods.txt")
        self.assertTrue(os.path.isfile(response.json()["storage_path"]))

    def test_async_knowledge_ingestion_exposes_real_pipeline_steps_and_resource_counts(self) -> None:
        project = self.client.post("/api/projects", json={"name": "知识库入库任务"}).json()
        created = self.client.post(
            f"/api/projects/{project['id']}/knowledge/upload-jobs?resource_type=paper",
            files={"file": ("methods.txt", b"Methods: logistic regression adjusted for age.", "text/plain")},
        )
        self.assertEqual(created.status_code, 202)
        job_id = created.json()["job_id"]
        job = self.client.get(f"/api/projects/{project['id']}/knowledge/upload-jobs/{job_id}")
        for _ in range(80):
            if job.json()["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
            job = self.client.get(f"/api/projects/{project['id']}/knowledge/upload-jobs/{job_id}")
        resources = self.client.get(f"/api/projects/{project['id']}/resources")

        self.assertEqual(job.status_code, 200)
        self.assertEqual(job.json()["status"], "completed")
        self.assertEqual([step["key"] for step in job.json()["steps"]], ["upload", "cleanup", "parse", "parent_store", "hybrid_index", "multimodal"])
        self.assertTrue(all(step["status"] == "completed" for step in job.json()["steps"]))
        self.assertGreater(resources.json()["resources"][0]["chunk_counts"]["l3"], 0)
        self.assertEqual(resources.json()["resources"][0]["index_status"], "indexed")

    def test_session_listing_includes_persisted_message_count(self) -> None:
        project = self.client.post("/api/projects", json={"name": "会话列表计数"}).json()
        session = self.client.post(
            f"/api/projects/{project['id']}/sessions",
            json={"title": "统计讨论"},
        ).json()
        sent = self.client.post(
            f"/api/projects/{project['id']}/sessions/{session['id']}/messages",
            json={"message": "请说明分析路径"},
        )

        listed = self.client.get(f"/api/projects/{project['id']}/sessions")

        self.assertEqual(listed.status_code, 200)
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(listed.json()["sessions"][0]["message_count"], 2)

    def test_project_resource_can_be_deleted_with_derived_chunks(self) -> None:
        project = self.client.post("/api/projects", json={"name": "删除知识资源"}).json()
        resource = self.client.post(
            f"/api/projects/{project['id']}/resources/text",
            json={"name": "delete-me.txt", "resource_type": "paper", "content": "Methods: logistic regression."},
        ).json()

        deleted = self.client.delete(f"/api/projects/{project['id']}/resources/{resource['id']}")
        resources = self.client.get(f"/api/projects/{project['id']}/resources")
        chunks = self.client.get(f"/api/resources/{resource['id']}/chunks")

        self.assertEqual(deleted.status_code, 202)
        self.assertEqual(deleted.json()["trash_entry"]["object_type"], "knowledge_resource")
        self.assertEqual(resources.json()["resources"], [])
        self.assertEqual(chunks.status_code, 404)

    def test_method_profile_preserves_evidence_excerpt(self) -> None:
        project = self.client.post("/api/projects", json={"name": "Methods"}).json()
        resource = self.client.post(
            f"/api/projects/{project['id']}/resources/text",
            json={"name": "study.md", "resource_type": "paper", "content": "Methods. Multivariable logistic regression adjusted for age and sex. Missing values used multiple imputation."},
        ).json()
        response = self.client.post(f"/api/resources/{resource['id']}/method-profile")
        self.assertEqual(response.status_code, 200)
        self.assertIn("logistic", response.json()["methods"][0]["excerpt"].lower())

    def test_knowledge_resource_has_persisted_section_chunks_and_profile(self) -> None:
        project = self.client.post("/api/projects", json={"name": "章节化项目"}).json()
        resource = self.client.post(
            f"/api/projects/{project['id']}/resources/text",
            json={
                "name": "methods.md",
                "resource_type": "paper",
                "content": "Abstract\n摘要内容。\nMethods\nStatistical analysis used logistic regression with age adjustment.\nResults\n结果内容。",
            },
        ).json()

        listed = self.client.get(f"/api/projects/{project['id']}/resources")
        chunks = self.client.get(f"/api/resources/{resource['id']}/chunks")
        first_profile = self.client.post(f"/api/resources/{resource['id']}/method-profile")
        second_profile = self.client.get(f"/api/resources/{resource['id']}/method-profile")

        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["resources"][0]["id"], resource["id"])
        self.assertEqual(chunks.status_code, 200)
        self.assertEqual(chunks.json()["chunks"][1]["section"].lower(), "methods")
        self.assertEqual(first_profile.status_code, 200)
        self.assertEqual(second_profile.json()["methods"], first_profile.json()["methods"])

    def test_dataset_recommendation_is_a_queued_worker_job(self) -> None:
        project = self.client.post("/api/projects", json={"name": "Worker 项目"}).json()
        dataset = self.client.post(
            f"/api/projects/{project['id']}/datasets/csv",
            json={"name": "cohort.csv", "content": "id,age,outcome\\n1,32,0\\n2,45,1\\n"},
        ).json()
        plan = self.client.post(
            f"/api/projects/{project['id']}/plans",
            json={"research_question": "年龄与结局是否相关？", "dataset_id": dataset["id"]},
        ).json()

        queued = self.client.post(f"/api/plans/{plan['id']}/recommend")
        run = self.client.get(f"/api/runs/{queued.json()['id']}")

        self.assertEqual(queued.status_code, 202)
        self.assertEqual(queued.json()["job_type"], "recommend")
        self.assertEqual(run.json()["status"], "queued")

    def test_project_run_history_is_available_after_reopening_a_project(self) -> None:
        project = self.client.post("/api/projects", json={"name": "运行历史"}).json()
        dataset = self.client.post(
            f"/api/projects/{project['id']}/datasets/csv",
            json={"name": "history.csv", "content": "id,outcome\n1,0\n2,1\n"},
        ).json()
        plan = self.client.post(
            f"/api/projects/{project['id']}/plans",
            json={
                "research_question": "验证项目级运行历史。", "dataset_id": dataset["id"],
                "config": {"analysis_plan": {
                    "plan_id": "ignored", "project_id": project["id"], "research_question": "验证项目级运行历史。",
                    "dataset_id": dataset["id"], "primary_outcomes": ["outcome"],
                    "analysis_steps": [{"step_id": "main", "method": "logistic-regression", "outcome": ["outcome"]}],
                    "missing_data_strategy": "complete-case analysis",
                }},
            },
        ).json()
        confirmed = self.confirm_after_review(project["id"], plan["id"])
        self.assertEqual(confirmed.status_code, 200)
        created = self.client.post(f"/api/plans/{plan['id']}/runs").json()

        response = self.client.get(f"/api/projects/{project['id']}/runs")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["runs"][0]["id"], created["id"])
        self.assertEqual(response.json()["runs"][0]["job_type"], "execute")

    def test_research_assistant_routes_to_review_not_direct_execution(self) -> None:
        project = self.client.post("/api/projects", json={"name": "Assistant 项目"}).json()
        response = self.client.post(
            f"/api/projects/{project['id']}/assistant/messages",
            json={"message": "我有数据，想做 logistic regression，请直接执行。", "dataset_id": None},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["route"], "plan_review")
        self.assertIn("确认", response.json()["message"])

    def test_plan_editor_writes_reviewed_skill_config_back_to_private_run_dir(self) -> None:
        project = self.client.post("/api/projects", json={"name": "编辑方案"}).json()
        target = storage_root / "projects" / project["id"] / "runs" / "draft" / "analysis_plan.yml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("status: proposed\n", encoding="utf-8")
        config = {"skill_plan_path": str(target), "skill_config": {"status": "proposed", "decisions_required": [], "research": {"primary_question": "测试研究问题"}}}
        plan = self.client.post(f"/api/projects/{project['id']}/plans", json={"research_question": "测试研究问题", "config": config}).json()

        response = self.client.put(f"/api/plans/{plan['id']}", json={"config": config})

        self.assertEqual(response.status_code, 200)
        self.assertIn("primary_question: 测试研究问题", target.read_text(encoding="utf-8"))
