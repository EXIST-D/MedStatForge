import os
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from fastapi.testclient import TestClient

from app.document_parser import Document, document_chunks, sanitize_text, section_chunks
from app.rag_types import ChunkPayload


_repo_root_env = os.getenv("MEDSTATFORGE_REPO_ROOT")
_source_path = Path(__file__).resolve()
REPO_ROOT = Path(_repo_root_env) if _repo_root_env else (_source_path.parents[3] if len(_source_path.parents) > 3 else Path("/repo"))
SOURCE_TESTS_AVAILABLE = (REPO_ROOT / "compose.yaml").is_file() and (REPO_ROOT / "services/embedding").is_dir()
from app.rag_retrieval import _auto_merge, retrieve
from app.rag_cache import cache_key
from app.rag_embedding import embed
from app.milvus_store import index_chunks
from app.main import app


class RagUpgradeTests(unittest.TestCase):
    def test_sanitize_text_removes_invisible_control_private_and_surrogate_characters(self) -> None:
        dirty = "Me\u200bthods\x00\ufeff\ue000\ud800: logistic regression"

        self.assertEqual(sanitize_text(dirty), "Methods: logistic regression")

    def test_section_chunks_builds_three_levels_with_parent_lineage_and_overlap(self) -> None:
        text = "Methods\n" + ("multivariable logistic regression adjusted for age and sex。" * 90)

        chunks = section_chunks(text, filename="paper.pdf", file_type="PDF", page_number=4)
        leaf = [item for item in chunks if item["chunk_level"] == 3]
        middle = [item for item in chunks if item["chunk_level"] == 2]
        roots = [item for item in chunks if item["chunk_level"] == 1]

        self.assertTrue(roots and middle and leaf)
        self.assertTrue(all(item["page_number"] == 4 for item in chunks))
        self.assertTrue(all(item["parent_chunk_id"] for item in leaf))
        self.assertTrue(all(item["root_chunk_id"] for item in leaf))
        self.assertTrue(any(leaf[0]["text"][-40:] in leaf[1]["text"] for _ in [0]))
        self.assertEqual(leaf[0]["chunk_level"], 3)

    @patch("app.document_parser.load_documents")
    def test_document_order_scope_keeps_duplicate_loader_page_numbers_unique(self, loader: Mock) -> None:
        """Repeated page metadata must not produce duplicate database IDs."""
        loader.return_value = [
            Document(page_content="Methods\nFirst page method text.", metadata={"page": 1}),
            Document(page_content="Methods\nSecond page method text.", metadata={"page": 1}),
        ]
        _, chunks = document_chunks(Path("duplicate-page.pdf"), filename="paper.pdf", file_type="PDF")

        source_ids = [chunk["source_chunk_id"] for chunk in chunks]
        self.assertEqual(len(source_ids), len(set(source_ids)))

    def test_chunk_payload_keeps_retrieval_metadata(self) -> None:
        item = ChunkPayload(id="chunk", resource_id="resource", project_id="project", text="x", section="Methods", page_number=2, chunk_level=3, chunk_idx=7, parent_chunk_id="parent", root_chunk_id="root", filename="paper.pdf", file_type="PDF")

        self.assertEqual(item.parent_chunk_id, "parent")
        self.assertEqual(item.root_chunk_id, "root")

    def test_uploaded_resource_persists_hierarchy_and_page_metadata(self) -> None:
        client = TestClient(app)
        project = client.post("/api/projects", json={"name": "Hierarchy persistence"}).json()
        resource = client.post(
            f"/api/projects/{project['id']}/resources/text",
            json={
                "name": "methods.md",
                "resource_type": "paper",
                "content": "Methods\n" + ("A logistic regression model adjusted for age and sex. " * 100),
            },
        ).json()

        chunks = client.get(f"/api/resources/{resource['id']}/chunks").json()["chunks"]
        leaf = next(item for item in chunks if item["chunk_level"] == 3)

        self.assertTrue(any(item["chunk_level"] == 1 for item in chunks))
        self.assertTrue(any(item["chunk_level"] == 2 for item in chunks))
        self.assertTrue(leaf["parent_chunk_id"])
        self.assertTrue(leaf["root_chunk_id"])
        self.assertEqual(leaf["filename"], "methods.md")

    def test_rag_query_returns_a_complete_trace_and_project_scoped_sources(self) -> None:
        client = TestClient(app)
        first = client.post("/api/projects", json={"name": "Project A"}).json()
        second = client.post("/api/projects", json={"name": "Project B"}).json()
        client.post(f"/api/projects/{first['id']}/resources/text", json={"name": "a.md", "resource_type": "paper", "content": "Methods\nLogistic regression adjusted for age."})
        client.post(f"/api/projects/{second['id']}/resources/text", json={"name": "b.md", "resource_type": "paper", "content": "Methods\nCox regression estimated hazard ratios."})

        response = client.post(f"/api/projects/{first['id']}/rag/query", json={"question": "Which regression adjusted for age?"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["trace_id"])
        self.assertIn("retrieval_mode", response.json()["trace"])
        self.assertIn("embedding_mode", response.json()["trace"]["retrievals"][0])
        self.assertTrue(all(item["resource_name"] == "a.md" for item in response.json()["results"]))

    def test_project_reindex_is_safe_when_native_milvus_is_disabled(self) -> None:
        client = TestClient(app)
        project = client.post("/api/projects", json={"name": "Reindex"}).json()
        client.post(f"/api/projects/{project['id']}/resources/text", json={"name": "r.md", "resource_type": "paper", "content": "Methods\nRegression."})

        response = client.post(f"/api/projects/{project['id']}/knowledge/reindex")

        self.assertEqual(response.status_code, 200)
        self.assertGreater(response.json()["leaf_chunks_indexed"], 0)

    def test_project_reprocess_rebuilds_existing_resource_hierarchy(self) -> None:
        client = TestClient(app)
        project = client.post("/api/projects", json={"name": "Reprocess"}).json()
        resource = client.post(
            f"/api/projects/{project['id']}/resources/text",
            json={"name": "legacy.md", "resource_type": "paper", "content": "Methods\n" + ("Cox regression adjusted for age. " * 100)},
        ).json()

        response = client.post(f"/api/projects/{project['id']}/knowledge/reprocess")
        chunks = client.get(f"/api/resources/{resource['id']}/chunks").json()["chunks"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["resources_reprocessed"], 1)
        self.assertTrue(any(chunk["chunk_level"] == 1 for chunk in chunks))

    def test_lexical_fallback_handles_chinese_query_and_keeps_leaf_metadata(self) -> None:
        chunks = [{
            "id": "leaf-1", "project_id": "project", "resource_id": "resource", "text": "方法：使用 Logistic regression，并对年龄和性别进行调整。",
            "section": "Methods", "page_number": 3, "filename": "paper.pdf", "file_type": "PDF", "chunk_level": 3,
            "chunk_idx": 0, "parent_chunk_id": "parent", "root_chunk_id": "root",
        }]

        results, trace = retrieve("project", "年龄调整的回归方法", chunks, top_k=1)

        self.assertEqual(trace["retrieval_mode"], "lexical_fallback")
        self.assertEqual(results[0]["page_number"], 3)

    @patch("app.rag_retrieval.embed")
    @patch("app.rag_retrieval.cache_get")
    def test_project_scoped_retrieval_cache_skips_an_unnecessary_embedding_call(self, cached: Mock, embedding: Mock) -> None:
        """Cache stores references only, but a cache hit should still save BGE work."""
        chunks = [{
            "id": "leaf-1", "project_id": "project", "resource_id": "resource", "text": "Methods logistic regression.",
            "section": "Methods", "page_number": 3, "filename": "paper.pdf", "file_type": "PDF", "chunk_level": 3,
            "chunk_idx": 0, "parent_chunk_id": "parent", "root_chunk_id": "root",
        }]
        cached.return_value = [{"id": "leaf-1", "score": 0.9}]

        results, trace = retrieve("project", "logistic regression", chunks, top_k=1, index_collection="snapshot")

        self.assertEqual(results[0]["id"], "leaf-1")
        self.assertTrue(trace["cache_hit"])
        embedding.assert_not_called()

    def test_retrieval_cache_key_changes_when_active_chunk_lineage_changes(self) -> None:
        first = cache_key(project_id="project", query="methods", index_collection="snapshot", chunk_signature="lineage-a")
        second = cache_key(project_id="project", query="methods", index_collection="snapshot", chunk_signature="lineage-b")
        self.assertNotEqual(first, second)

    @patch("app.rag_embedding.httpx.post")
    def test_embedding_uses_private_service_and_normalizes_returned_vectors(self, post: Mock) -> None:
        post.return_value.raise_for_status.return_value = None
        post.return_value.json.return_value = {"model": "BAAI/bge-m3", "dimension": 1024, "vectors": [[3.0, 4.0] + [0.0] * 1022]}
        with patch.dict("os.environ", {"EMBEDDING_ENABLED": "true", "EMBEDDING_SERVICE_URL": "http://embedding:8080"}, clear=False):
            vectors, trace = embed(["logistic regression"])

        self.assertEqual(trace["embedding_mode"], "bge_m3_service")
        self.assertAlmostEqual(sum(value * value for value in vectors[0]), 1.0)

    def test_auto_merge_can_promote_sibling_leaves_through_l2_to_l1(self) -> None:
        root = {"id": "root", "text": "Complete Methods", "chunk_level": 1, "parent_chunk_id": "", "root_chunk_id": "root"}
        parents = [
            {"id": "l2a", "text": "Model A", "chunk_level": 2, "parent_chunk_id": "root", "root_chunk_id": "root"},
            {"id": "l2b", "text": "Model B", "chunk_level": 2, "parent_chunk_id": "root", "root_chunk_id": "root"},
        ]
        leaves = [
            {"id": f"leaf-{parent['id']}-{index}", "text": "regression", "score": 0.8, "chunk_level": 3, "parent_chunk_id": parent["id"], "root_chunk_id": "root"}
            for parent in parents for index in range(2)
        ]

        merged, trace = _auto_merge(leaves, [root, *parents, *leaves])

        self.assertEqual([item["id"] for item in merged], ["root"])
        self.assertEqual(trace["auto_merge_steps"], 2)

    def test_missing_evidence_enters_hitl_and_can_resume_directional_retrieval(self) -> None:
        client = TestClient(app)
        project = client.post("/api/projects", json={"name": "Evidence clarification"}).json()

        query = client.post(f"/api/projects/{project['id']}/rag/query", json={"question": "请复现没有上传的随机对照试验方法"})
        resumed = client.post(f"/api/projects/{project['id']}/rag/traces/{query.json()['trace_id']}/resume", json={"answer": "请只检索统计学方法章节"})

        self.assertEqual(query.status_code, 200)
        self.assertEqual(query.json()["trace"]["retrieval_status"], "clarify")
        self.assertEqual(resumed.status_code, 200)

    @patch("app.milvus_store._client")
    @patch("app.milvus_store.embed")
    def test_native_index_flushes_before_queryable_hybrid_retrieval(self, embedding: Mock, client_factory: Mock) -> None:
        client = Mock(); client.has_collection.return_value = True; client_factory.return_value = client
        client.query.return_value = [{"chunk_id": "chunk", "project_id": "project", "resource_id": "resource", "chunk_level": 3}]
        embedding.return_value = ([[0.0] * 1024], {"embedding_mode": "test"})

        index_chunks([{"id": "chunk", "project_id": "project", "resource_id": "resource", "text": "Methods", "section": "Methods", "page_number": 1, "filename": "paper.pdf", "file_type": "PDF", "chunk_level": 3, "chunk_idx": 0, "parent_chunk_id": "parent", "root_chunk_id": "root"}])

        client.flush.assert_called_once_with(collection_name=unittest.mock.ANY)
        client.load_collection.assert_called_once_with(collection_name=unittest.mock.ANY)

    @unittest.skipUnless(SOURCE_TESTS_AVAILABLE, "requires the repository source mount")
    def test_embedding_image_uses_domestic_package_and_model_mirrors(self) -> None:
        dockerfile = (REPO_ROOT / "services/embedding/Dockerfile").read_text(encoding="utf-8")
        requirements = (REPO_ROOT / "services/embedding/requirements.txt").read_text(encoding="utf-8")

        self.assertIn("mirrors.aliyun.com", dockerfile)
        self.assertIn("hf-mirror.com", dockerfile)
        self.assertIn("download.pytorch.org/whl/cpu", requirements)
        self.assertIn("torch==2.6.0+cpu", requirements)

    @unittest.skipUnless(SOURCE_TESTS_AVAILABLE, "requires the repository source mount")
    def test_embedding_service_prefers_modelscope_snapshot_cache(self) -> None:
        app_source = (REPO_ROOT / "services/embedding/app.py").read_text(encoding="utf-8")
        requirements = (REPO_ROOT / "services/embedding/requirements.txt").read_text(encoding="utf-8")

        self.assertIn("snapshot_download", app_source)
        self.assertIn("modelscope", requirements)
        self.assertIn('MODELSCOPE_CACHE', app_source)

    @unittest.skipUnless(SOURCE_TESTS_AVAILABLE, "requires the repository source mount")
    def test_embedding_entrypoint_preloads_only_sentence_transformer_artifacts(self) -> None:
        entrypoint = (REPO_ROOT / "services/embedding/entrypoint.py").read_text(encoding="utf-8")

        self.assertIn("allow_patterns", entrypoint)
        self.assertIn("pytorch_model.bin", entrypoint)
        self.assertNotIn('"onnx/*"', entrypoint)
        self.assertIn("hf-mirror.com", entrypoint)
        self.assertIn("embedding_server:app", entrypoint)
        self.assertIn("_cached_model_dir", entrypoint)

    @unittest.skipUnless(SOURCE_TESTS_AVAILABLE, "requires the repository source mount")
    def test_embedding_volume_persists_the_entire_model_cache_root(self) -> None:
        compose = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")

        self.assertIn("embedding_model_cache:/models", compose)

    @unittest.skipUnless(SOURCE_TESTS_AVAILABLE, "requires the repository source mount")
    def test_embedding_compose_command_starts_the_service_entrypoint(self) -> None:
        compose = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")

        self.assertIn('command: ["python", "entrypoint.py"]', compose)
