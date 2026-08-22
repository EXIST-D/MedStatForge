"""Native-first, page-selective OCR integration for private resources."""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from app.document_parser import document_chunks, section_chunks
from app.document_quality import document_quality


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
    content, chunks = document_chunks(path, filename=filename, file_type=file_type, progress=progress)
    quality = document_quality(chunks)
    quality["native_parser_version"] = "document-parser/v2"
    if path.suffix.lower() != ".pdf" or not quality["ocr_required_pages"]:
        quality["ocr_status"] = "not_required" if not quality["ocr_required_pages"] else "not_applicable"
        return content, chunks, quality
    pages = [int(item) for item in quality["ocr_required_pages"]]
    if progress is not None:
        progress(96, f"正在为 {len(pages)} 个低质量页面请求本地 OCR")
    ocr_text, error = _ocr_pages(path, pages)
    if not ocr_text:
        quality["ocr_status"] = "unavailable" if error == "unavailable" else "failed"
        quality["ocr_error"] = error
        return content, chunks, quality
    by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for chunk in chunks:
        by_page[int(chunk.get("page_number") or 1)].append(chunk)
    merged: list[dict[str, Any]] = []
    for page in sorted(by_page):
        if page in ocr_text:
            merged.extend(section_chunks(
                ocr_text[page], filename=filename, file_type=file_type, page_number=page,
                source_scope=f"ocr-page-{page}",
            ))
        else:
            merged.extend(by_page[page])
    quality = document_quality(merged)
    quality.update({
        "native_parser_version": "document-parser/v2",
        "ocr_status": "completed",
        "ocr_replaced_pages": sorted(ocr_text),
        "ocr_required_pages_before": pages,
        "ocr_engine": "tesseract",
    })
    if progress is not None:
        progress(98, f"已完成 {len(ocr_text)} 个页面的 OCR 质量替换")
    return _text_from_roots(merged), merged, quality
