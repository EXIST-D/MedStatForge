"""Parser-quality and method-region utilities without copying source text."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any


# v4 distinguishes physical PDF pages from logical JATS sections.
PARSER_VERSION = "document-parser/v4"
_METHOD_HEADING = re.compile(
    r"\b(methods?|materials?\s+and\s+methods|statistical\s+analysis|data\s+analysis|study design|participants|outcomes|statistical methods|statistical analyses)\b|"
    r"(?:方法|统计学方法|数据分析)", re.IGNORECASE,
)


def document_quality(chunks: list[dict[str, Any]], *, page_numbers: Iterable[int] = ()) -> dict[str, Any]:
    """Summarise quality from derived chunks; source text is never returned."""
    by_page: dict[int, list[str]] = defaultdict(list)
    # L1 blocks avoid counting repeated descendant text three times.
    for chunk in chunks:
        if int(chunk.get("chunk_level", 3)) != 1:
            continue
        page = int(chunk.get("page_number") or 1)
        by_page[page].append(str(chunk.get("text") or ""))
    if not by_page and chunks:
        by_page[1] = [str(item.get("text") or "") for item in chunks if int(item.get("chunk_level", 3)) == 3]
    for page in page_numbers:
        by_page.setdefault(page, [])
    pages: list[dict[str, Any]] = []
    ocr_required: list[int] = []
    for page in sorted(by_page):
        text = "\n".join(by_page[page]).strip()
        visible = sum(character.isalnum() or "\u4e00" <= character <= "\u9fff" for character in text)
        replacement = text.count("�")
        chars = len(text)
        quality = 100
        if chars < 40:
            quality -= 65
        elif chars < 160:
            quality -= 30
        if chars and replacement / chars > 0.02:
            quality -= 40
        if chars and visible / chars < 0.2:
            quality -= 25
        quality = max(0, min(100, quality))
        ocr_needed = quality < 55
        if ocr_needed:
            ocr_required.append(page)
        pages.append({"page": page, "character_count": chars, "quality_score": quality, "ocr_needed": ocr_needed})
    scores = [int(item["quality_score"]) for item in pages]
    return {
        "schema_version": "document-quality/v1",
        "page_count": len(pages),
        "pages": pages,
        "mean_quality_score": round(sum(scores) / len(scores), 2) if scores else 0.0,
        "ocr_required_pages": ocr_required,
        "parser_mode": "native_with_optional_ocr",
        "ocr_status": "not_required" if not ocr_required else "pending_or_unavailable",
    }


def method_region_candidates(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return section/page boundaries and source chunk IDs, never excerpts."""
    groups: dict[tuple[str, int], list[str]] = defaultdict(list)
    for chunk in chunks:
        section = str(chunk.get("section") or "unclassified").strip()
        if not _METHOD_HEADING.search(section):
            continue
        page = int(chunk.get("page_number") or 1)
        chunk_id = str(chunk.get("id") or "")
        if chunk_id and int(chunk.get("chunk_level", 3)) == 3:
            groups[(section, page)].append(chunk_id)
    candidates: list[dict[str, Any]] = []
    for (heading, page), ids in sorted(groups.items(), key=lambda item: (item[0][1], item[0][0])):
        candidates.append({
            "heading": heading, "page_start": page, "page_end": page,
            "quality_score": 100, "chunk_ids": list(dict.fromkeys(ids)), "status": "candidate",
        })
    return candidates
