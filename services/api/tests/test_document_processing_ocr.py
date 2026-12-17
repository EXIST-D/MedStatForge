"""Unit coverage for page-selective OCR replacement and safe degradation."""

from __future__ import annotations

from pathlib import Path

from app.document_parser import section_chunks
from app.document_processing import parse_document_with_quality


def test_low_quality_pdf_page_is_replaced_by_ocr_without_recording_text_in_quality(monkeypatch) -> None:
    native = section_chunks("x", filename="scan.pdf", file_type="PDF", page_number=1, source_scope="native")

    monkeypatch.setattr("app.document_processing.document_chunks", lambda *args, **kwargs: ("x", native))
    monkeypatch.setattr("app.document_processing._ocr_pages", lambda path, pages: ({1: "Methods\nOCR recovered statistical analysis."}, None))

    content, chunks, quality = parse_document_with_quality(Path("/tmp/scan.pdf"), filename="scan.pdf", file_type="PDF")

    assert "OCR recovered" in content
    assert any("OCR recovered" in str(item["text"]) for item in chunks)
    assert quality["ocr_status"] == "completed"
    assert quality["ocr_replaced_pages"] == [1]
    assert "OCR recovered" not in str(quality)


def test_scan_only_and_mixed_pdf_pages_keep_their_physical_page_numbers(monkeypatch):
    from langchain_core.documents import Document

    pages = [
        Document(page_content="", metadata={"page": 0}),
        Document(page_content="Native text is kept on the middle page with sufficient detail.", metadata={"page": 1}),
        Document(page_content="", metadata={"page": 2}),
    ]
    monkeypatch.setattr("app.document_parser.load_documents", lambda path: pages)
    monkeypatch.setattr("app.document_processing._ocr_pages", lambda path, selected: (
        {page: f"Scanned page {page} recovered from the private document." for page in selected}, None,
    ))
    path = Path("mixed.pdf")
    content, chunks, quality = parse_document_with_quality(path, filename=path.name, file_type="PDF")
    assert quality["ocr_replaced_pages"] == [1, 3]
    assert [c["page_number"] for c in chunks if c["chunk_level"] == 1] == [1, 2, 3]
    assert content.index("Scanned page 1") < content.index("Native text") < content.index("Scanned page 3")
    pages[:] = pages[:1]
    content, _, quality = parse_document_with_quality(path, filename=path.name, file_type="PDF")
    assert quality["ocr_status"] == "completed" and "Scanned page 1" in content


def test_long_scan_respects_ocr_request_limit_without_losing_pages(monkeypatch):
    from langchain_core.documents import Document

    docs = [Document(page_content="") for _ in range(51)]
    monkeypatch.setattr("app.document_parser.load_documents", lambda path: docs)
    batches = []

    def recognise(path, selected):
        batches.append(selected)
        return {page: "Scanned text with enough detail to satisfy the quality check." for page in selected}, None

    monkeypatch.setattr("app.document_processing._ocr_pages", recognise)
    _, _, quality = parse_document_with_quality(Path("long.pdf"), filename="long.pdf", file_type="PDF")
    assert all(len(batch) <= 50 for batch in batches)
    assert quality["ocr_replaced_pages"] == list(range(1, 52))
