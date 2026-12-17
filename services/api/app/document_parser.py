"""Private-document ingestion: loaders, Unicode cleanup and hierarchical chunks.

The primary path uses LangChain loaders so parsing behaviour stays extensible.
Narrow local fallbacks keep the local workbench usable when an optional loader
dependency is unavailable; fallbacks are reported in ingestion metadata rather
than pretending an OCR/semantic parser was used.
"""

from __future__ import annotations

import re
import unicodedata
from app.knowledge_privacy import redact
from app.research_documents import pdf_layout, jats_sections
from pathlib import Path
from typing import Any, Callable

try:  # Optional at import time so a temporary dependency outage cannot block uploads.
    from langchain_core.documents import Document
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:  # pragma: no cover - exercised by the isolated fallback path.
    from dataclasses import dataclass, field

    @dataclass
    class Document:  # type: ignore[no-redef]
        page_content: str
        metadata: dict[str, Any] = field(default_factory=dict)

    RecursiveCharacterTextSplitter = None  # type: ignore[assignment,misc]


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INVISIBLE = re.compile(r"[\u200b-\u200d\ufeff\u200f\u202a-\u202e]")
_PRIVATE_USE = re.compile(r"[\ue000-\uf8ff]")
_SECTION = re.compile(r"^(?:#{1,6}\s+)?(?:\d+(?:\.\d+)*[.)、]?\s*)?(abstract|introduction|methods?|materials and methods|statistical analys(?:is|es)|data analysis|statistical methods|study design|participants|outcomes|sensitivity analyses|统计分析|数据分析|研究方法|results?|discussion|conclusion|references|参考文献|摘要|引言|方法|统计学方法|结果|讨论|结论)[:：]?\s*$", re.I)

LEVELS = {
    1: (2400, 400),
    2: (1200, 200),
    3: (800, 100),
}
SEPARATORS = ["\n\n", "。", "！", "？", ". ", "\n", "，", "、", " ", ""]


def sanitize_text(text: str) -> str:
    """Normalize text before it can enter a database, vector index or prompt."""
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub("", text)
    text = _PRIVATE_USE.sub("", text)
    # ``surrogatepass`` values can survive malformed Office/PDF input in Python.
    return text.encode("utf-8", "ignore").decode("utf-8", "ignore")


def _html_documents(path: Path) -> list[Document]:
    from bs4 import BeautifulSoup
    from bs4.element import Comment

    raw = path.read_bytes()
    try:
        html = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        html = raw.decode("gb18030", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    for node in soup(["script", "style", "noscript", "template", "iframe", "svg"]):
        node.decompose()
    for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    parts: list[str] = []
    for element in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "td", "th"], limit=8000):
        text = sanitize_text(element.get_text(" ", strip=True))
        if not text:
            continue
        prefix = "#" * int(element.name[1]) + " " if element.name in {"h1", "h2", "h3", "h4"} else ""
        parts.append(prefix + text)
    linear = "\n".join(parts).strip() or sanitize_text(root.get_text("\n", strip=True))
    sections = re.split(r"(?m)^(?=##\s+.+$)", linear) or [linear]
    return [Document(page_content=value.strip(), metadata={"page": index, "section_title": value.split("\n", 1)[0].removeprefix("## ")}) for index, value in enumerate(sections, start=1) if value.strip()]


def load_documents(path: Path, *, links=None) -> list[Document]:
    """Load supported resources using LangChain loaders where applicable."""
    suffix = path.suffix.lower()
    if suffix in {".xml", ".nxml"}:
        return [Document(page_content=body, metadata={"page": i, "heading": label or "unclassified"})
                for i, (label, body) in enumerate(jats_sections(path, links=links), 1)]
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        # A standalone image has no untrusted text payload at this boundary.
        # Its usable content is produced later by the privacy-gated visual
        # evidence pipeline, while this minimal source marker retains a
        # versioned knowledge-resource shell and upload progress contract.
        return [Document(page_content=f"图像资源：{path.name}\n视觉证据正在等待本地隐私检查与处理。", metadata={"page": 1})]
    if suffix in {".txt", ".md", ".csv", ".py", ".r"}:
        return [Document(page_content=path.read_text(encoding="utf-8", errors="replace"), metadata={"page": 1})]
    if suffix in {".html", ".htm"}:
        return _html_documents(path)
    try:
        if suffix == ".pdf":
            try:
                return [Document(page_content=body, metadata={"page": i, "extra": extra, "layout": layout})
                        for i, (body, extra, layout) in enumerate(pdf_layout(path), 1)]
            except Exception:
                pass
            from langchain_community.document_loaders import PyPDFLoader
            return PyPDFLoader(str(path)).load()
        if suffix in {".docx", ".doc"}:
            from langchain_community.document_loaders import Docx2txtLoader
            return Docx2txtLoader(str(path)).load()
        if suffix in {".xlsx", ".xls"}:
            from langchain_community.document_loaders import UnstructuredExcelLoader
            return UnstructuredExcelLoader(str(path), mode="elements").load()
        if suffix == ".pptx":
            # python-pptx keeps slide order, which is the citation boundary
            # used by both textual chunks and embedded-image occurrences.
            from pptx import Presentation
            presentation = Presentation(str(path))
            return [Document(
                page_content="\n".join(shape.text for shape in slide.shapes if hasattr(shape, "text") and str(shape.text).strip()),
                metadata={"page": index},
            ) for index, slide in enumerate(presentation.slides, start=1)]
    except Exception:
        # Lightweight fallbacks deliberately retain page metadata where it is
        # available. They do not claim to handle scanned PDFs or document OCR.
        if suffix == ".pdf":
            from pypdf import PdfReader
            return [Document(page_content=page.extract_text() or "", metadata={"page": index}) for index, page in enumerate(PdfReader(str(path)).pages, start=1)]
        if suffix in {".docx", ".doc"}:
            from docx import Document as WordDocument
            return [Document(page_content="\n".join(p.text for p in WordDocument(str(path)).paragraphs), metadata={"page": 1})]
        if suffix in {".xlsx", ".xls"}:
            from openpyxl import load_workbook
            book = load_workbook(path, read_only=True, data_only=True)
            return [Document(page_content="\n".join(" ".join(map(str, row)) for row in sheet.iter_rows(values_only=True) if any(value is not None for value in row)), metadata={"page": index, "sheet_name": sheet.title}) for index, sheet in enumerate(book.worksheets, start=1)]
        if suffix == ".pptx":
            from pptx import Presentation
            presentation = Presentation(str(path))
            return [Document(page_content="\n".join(shape.text for shape in slide.shapes if hasattr(shape, "text") and str(shape.text).strip()), metadata={"page": index}) for index, slide in enumerate(presentation.slides, start=1)]
    raise ValueError(f"unsupported resource type: {suffix}")


def extract(path: Path) -> str:
    """Backward-compatible plain extracted text accessor."""
    return "\n\n".join(sanitize_text(document.page_content) for document in load_documents(path) if document.page_content).strip()


def _section_for(text: str, inherited: str) -> str:
    for line in text.splitlines()[:8]:
        candidate = line.strip()
        if _SECTION.match(candidate):
            return candidate.lstrip("#").strip()
    return inherited


def _split(text: str, *, level: int, metadata: dict[str, Any]) -> list[dict[str, Any]]:
    size, overlap = LEVELS[level]
    if RecursiveCharacterTextSplitter is not None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap, add_start_index=True, separators=SEPARATORS)
        return [{**metadata, "text": sanitize_text(doc.page_content).strip(), "start_index": doc.metadata.get("start_index", 0)} for doc in splitter.create_documents([text], [metadata]) if sanitize_text(doc.page_content).strip()]
    # The fallback mirrors RecursiveCharacterTextSplitter's principal contract:
    # break on the strongest available boundary, then retain the configured
    # overlap. It exists only while the optional LangChain package is absent.
    values: list[dict[str, Any]] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = max((text.rfind(separator, start, end) for separator in SEPARATORS[:-1] if separator), default=-1)
            if boundary > start + size // 2:
                end = boundary + 1
        value = sanitize_text(text[start:end]).strip()
        if value:
            values.append({**metadata, "text": value, "start_index": start})
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return values


def section_chunks(
    text: str,
    size: int | None = None,
    *,
    filename: str = "",
    file_type: str = "",
    page_number: int | None = None,
    source_scope: str | None = None,
    inherited: str = "unclassified",
) -> list[dict[str, Any]]:
    """Create L1/L2/L3 chunks, preserving parent/root lineage and overlap.

    ``size`` is retained only for the legacy call signature; the upgrade always
    uses the documented 2400/1200/800 hierarchy with 400/200/100 overlap.
    """
    del size
    clean = redact(sanitize_text(text)).strip()
    if not clean:
        return []
    sections: list[tuple[str, str]] = []
    active = inherited; lines: list[str] = []
    for line in clean.splitlines():
        candidate = line.strip()
        if _SECTION.match(candidate):
            if lines and "\n".join(lines).strip(): sections.append((active, "\n".join(lines)))
            active = candidate.lstrip("#").strip(); lines = []
        else: lines.append(line)
    if lines and "\n".join(lines).strip(): sections.append((active, "\n".join(lines)))
    if not sections: sections = [(_section_for(clean, "unclassified"), clean)]
    roots: list[dict[str, Any]] = []
    for section, section_text in sections:
        base = {"filename": filename, "file_type": file_type, "page_number": page_number, "section": section}
        roots.extend(_split(section_text, level=1, metadata=base))
    output: list[dict[str, Any]] = []
    branches: list[tuple[dict[str, Any], str]] = []
    # Persist every L1 in document order first so section browsing remains
    # intuitive; then emit its descendants while keeping explicit lineage.
    scope = source_scope or f"p{page_number or 0}"
    for root_index, root in enumerate(roots):
        # PDF loader page metadata is not guaranteed unique.  ``source_scope``
        # is a document-order identity; ``page_number`` remains user-facing.
        root_id = f"{filename or 'inline'}::{scope}::l1::{root_index}"
        output.append({**root, "chunk_level": 1, "chunk_idx": len(output), "parent_chunk_id": "", "root_chunk_id": root_id, "source_chunk_id": root_id})
        branches.append((root, root_id))
    for root, root_id in branches:
        base = {key: root[key] for key in ("filename", "file_type", "page_number", "section")}
        for middle_index, middle in enumerate(_split(root["text"], level=2, metadata=base)):
            middle_id = f"{root_id}::l2::{middle_index}"
            output.append({**base, "text": middle["text"], "chunk_level": 2, "chunk_idx": len(output), "parent_chunk_id": root_id, "root_chunk_id": root_id, "source_chunk_id": middle_id})
            for leaf_index, leaf in enumerate(_split(middle["text"], level=3, metadata=base)):
                leaf_id = f"{middle_id}::l3::{leaf_index}"
                output.append({**base, "text": leaf["text"], "chunk_level": 3, "chunk_idx": len(output), "parent_chunk_id": middle_id, "root_chunk_id": root_id, "source_chunk_id": leaf_id})
    return output


def document_chunks(
    path: Path,
    *,
    filename: str | None = None,
    file_type: str | None = None,
    progress: Callable[[int, str], None] | None = None,
    pdf_pages: set[int] | None = None,
    links: list[dict] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Parse all pages then build hierarchical chunks without crossing pages."""
    docs = load_documents(path, links=links) if path.suffix.lower() in {".xml", ".nxml"} else load_documents(path)
    if progress is not None:
        progress(12, f"已读取 {len(docs)} 个页面或工作表，正在清洗文本")
    resolved_name = filename or path.name
    resolved_type = file_type or path.suffix.lower().lstrip(".").upper()
    extracted: list[str] = []
    chunks: list[dict[str, Any]] = []
    total = max(1, len(docs))
    previous = "unclassified"
    for index, document in enumerate(docs, start=1):
        # Both PDF loaders emit one document per physical page, but their
        # metadata uses different numbering conventions. Count blank scans too.
        if path.suffix.lower() == ".pdf":
            page = index
            if pdf_pages is not None:
                pdf_pages.add(page)
        else:
            try:
                page = int(document.metadata.get("page", index))
            except (TypeError, ValueError):
                page = index
        page_text = redact(sanitize_text(document.page_content))
        if page_text.strip():
            extracted.append(page_text)
            group = section_chunks(
                page_text, filename=resolved_name, file_type=resolved_type, page_number=page,
                inherited=document.metadata.get("heading") or previous,
                source_scope=f"document-entry-{index}",
            )
            chunks.extend(group)
            if path.suffix.lower() == ".pdf" and group:
                previous = group[-1]["section"]
        for n, (label, extra) in enumerate(document.metadata.get("extra", [])):
            extracted.append(redact(extra))
            chunks.extend(section_chunks(extra, filename=resolved_name, file_type=resolved_type,
                page_number=page, source_scope=f"document-{index}-extra-{n}", inherited=label))
        if progress is not None:
            percent = 15 + round(index / total * 75)
            progress(percent, f"正在解析第 {index}/{total} 个页面或工作表，构建三级分块")
    if progress is not None:
        progress(94, f"正文清洗完成，已得到 {len(chunks)} 个候选分层块")
    return "\n\n".join(extracted).strip(), chunks
