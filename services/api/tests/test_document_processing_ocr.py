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
