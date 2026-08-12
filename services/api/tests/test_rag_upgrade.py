import unittest

from app.document_parser import sanitize_text, section_chunks
from app.rag_types import ChunkPayload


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

    def test_chunk_payload_keeps_retrieval_metadata(self) -> None:
        item = ChunkPayload(id="chunk", resource_id="resource", project_id="project", text="x", section="Methods", page_number=2, chunk_level=3, chunk_idx=7, parent_chunk_id="parent", root_chunk_id="root", filename="paper.pdf", file_type="PDF")

        self.assertEqual(item.parent_chunk_id, "parent")
        self.assertEqual(item.root_chunk_id, "root")
