"""Native-first, page-selective OCR integration for private resources."""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from app.document_parser import document_chunks, section_chunks
from app.document_quality import PARSER_VERSION, document_quality


def _text_from_roots(chunks: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        str(item.get("text") or "") for item in chunks if int(item.get("chunk_level", 3)) == 1
    ).strip()


def _ocr_pages(path: Path, pages: list[int]) -> tuple[dict[int, str], str | None]:
    url = os.getenv("OCR_SERVICE_URL", "").strip()
    if not url:
        return {}, "unavailable"
    timeout = float(os.getenv("OCR_TIMEOUT_SECONDS", "45"))
    try:
        response = httpx.post(
            f"{url.rstrip('/')}/ocr/pdf", json={"file_path": str(path), "pages": pages}, timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        result = {
            int(item["page"]): str(item.get("text") or "").strip()
            for item in payload.get("pages", []) if isinstance(item, dict) and str(item.get("text") or "").strip()
        }
        return result, None
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        return {}, type(exc).__name__


def parse_document_with_quality(
    path: Path, *, filename: str, file_type: str, progress: Callable[[int, str], None] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Parse a resource and selectively replace poor native PDF pages by OCR.

    The return contains source text only for immediate private chunk storage;
    callers persist the separate quality object without excerpts or row data.
    """
    pdf_pages: set[int] = set()
    links = []
    content, chunks = document_chunks(
        path, filename=filename, file_type=file_type, progress=progress, pdf_pages=pdf_pages, links=links,
    )
    quality = document_quality(chunks, page_numbers=pdf_pages)
    quality["native_parser_version"] = PARSER_VERSION
    if path.suffix.lower() in {".xml", ".nxml"}:
        quality.update(parser_mode="jats", locator="section", section_links=links,
                       ocr_required_pages=[], ocr_status="not_applicable")
        for page in quality["pages"]:
            page["ocr_needed"] = False
        return content, chunks, quality
    if path.suffix.lower() != ".pdf" or not quality["ocr_required_pages"]:
        quality["ocr_status"] = "not_required" if not quality["ocr_required_pages"] else "not_applicable"
        return content, chunks, quality
    pages = [int(item) for item in quality["ocr_required_pages"]]
    if progress is not None:
        progress(96, f"正在为 {len(pages)} 个低质量页面请求本地 OCR")
    # Keep requests below the OCR service's 50-page ceiling and bound latency.
    ocr_text: dict[int, str] = {}
    error = None
    for offset in range(0, len(pages), 10):
        batch = pages[offset:offset + 10]
        results, batch_error = _ocr_pages(path, batch)
        ocr_text.update({page: results[page] for page in batch if results.get(page)})
        if batch_error:
            error = batch_error
            break
    if not ocr_text:
        quality["ocr_error"] = error
        quality["ocr_status"] = "unavailable" if error == "unavailable" else "failed"
        return content, chunks, quality
    by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for chunk in chunks:
        by_page[int(chunk.get("page_number") or 1)].append(chunk)
    merged: list[dict[str, Any]] = []
    accepted = []
    previous = "unclassified"
    for page in sorted(by_page.keys() | ocr_text.keys()):
        native = by_page[page]
        if page in ocr_text:
            candidate = section_chunks(ocr_text[page], filename=filename, file_type=file_type,
                         page_number=page, source_scope=f"ocr-page-{page}", inherited=previous)
            def quality_key(group):
                return document_quality(group, page_numbers=[page])["mean_quality_score"], len(_text_from_roots(group))
            if candidate and quality_key(candidate) > quality_key(native):
                native = candidate + [c for c in native if str(c["section"]).startswith(("Table ", "Fig", "图"))]
                accepted.append(page)
        for c in native:
            if c["section"] == "unclassified":
                c["section"] = previous
            if not str(c["section"]).startswith(("Table ", "Fig", "图")):
                previous = c["section"]
        merged.extend(native)
    quality = document_quality(merged, page_numbers=pdf_pages)
    if error:
        quality["ocr_error"] = error
    quality.update({
        "native_parser_version": PARSER_VERSION,
        "ocr_status": "completed" if len(accepted) == len(pages) else "partial",
        "ocr_replaced_pages": accepted, "ocr_rejected_pages": sorted(set(ocr_text) - set(accepted)),
        "ocr_required_pages_before": pages,
        "ocr_engine": "tesseract",
    })
    if progress is not None:
        progress(98, f"已完成 {len(accepted)} 个页面的 OCR 质量替换")
    return _text_from_roots(merged), merged, quality
