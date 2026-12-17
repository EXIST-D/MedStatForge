"""Page-aware research layout, JATS sections, table rows and figure captions."""
from __future__ import annotations

import re
from pathlib import Path
from defusedxml import ElementTree as ET
from app.knowledge_privacy import redact

FIGURE = re.compile(r"(?:fig(?:ure)?\.?|图)\s*\d+", re.I)
CHARTS = {
    "forest": r"forest plot|森林图",
    "roc": r"\bROC\b|receiver operating characteristic|受试者工作特征",
    "survival": r"Kaplan[-– ]Meier|生存曲线",
    "network": r"network (?:plot|graph|structure)|网络图",
    "flow": r"flow (?:chart|diagram)|流程图",
}


def chart_kind(caption):
    return next((k for k, pattern in CHARTS.items() if re.search(pattern, caption, re.I)), "figure")


def compact(value):
    return " ".join("".join(value.itertext()).split()) if value is not None else ""


def row_lines(title, rows, header_count=1):
    if not rows:
        return []
    headers = [" / ".join(dict.fromkeys(row[i] for row in rows[:header_count] if i < len(row) and row[i]))
               for i in range(max(map(len, rows)))]
    return [f"{title[:180]} | row {num} | " + " | ".join(
        f"{headers[i] or 'col '+str(i+1)} = {cell}" for i, cell in enumerate(row) if cell)
        for num, row in enumerate(rows[header_count:], 1) if any(row)]


def paragraph_text(node):
    """Keep inline markup and tails, but never duplicate tables/captions in a paragraph."""
    def parts(element):
        yield element.text or ""
        for child in element:
            if child.tag not in {"table-wrap", "fig", "supplementary-material", "table-wrap-group"}:
                yield from parts(child)
            yield child.tail or ""
    return " ".join("".join(parts(node)).split())


def jats_sections(path: Path, *, links=None):
    root = ET.parse(path, forbid_entities=True, forbid_external=True).getroot()
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    if root.tag != "article" or root.find("body") is None:
        raise ValueError("需要包含 article/body 的 JATS 论文全文")
    sections = []
    references = []
    targets = {}
    def add(label, body, *, element=None, refs=()):
        if body.strip():
            sections.append((redact(label[:150]), redact(body.strip())))
            if element is not None and element.get("id"):
                targets[element.get("id")] = len(sections)
            references.extend((len(sections), kind, rid) for kind, rid in refs)
    add("Abstract", compact(root.find("./front/article-meta/title-group/article-title")) + "\n" +
        compact(root.find("./front/article-meta/abstract")))
    def visit(parent, heading):
        paragraphs, refs = [], []
        for node in parent:
            if node.tag == "sec":
                add(heading, "\n".join(paragraphs), refs=refs)
                paragraphs, refs = [], []
                label = compact(node.find("title"))
                if node.get("sec-type") in {"ref-list", "associated-data"} or label.lower() in ("references", "associated data"):
                    continue
                visit(node, " / ".join(x for x in (heading, label) if x))
            elif node.tag == "p":
                paragraphs.append(paragraph_text(node))
                for xref in node.iter("xref"):
                    kind = xref.get("ref-type")
                    if kind in {"fig", "table", "supplementary-material", "app"}:
                        refs.extend((kind, rid) for rid in xref.get("rid", "").split())
        add(heading, "\n".join(paragraphs), refs=refs)
    visit(root.find("body"), "")
    for element in root.findall(".//table-wrap"):
        label = compact(element.find("label")) or element.get("id", "Table")
        title = label + " " + compact(element.find("caption"))
        rows = []
        spans = {}
        for tr in element.findall(".//tr"):
            row = []
            def carry():
                while len(row) in spans:
                    i = len(row)
                    text, left = spans.pop(i)
                    row.append(text)
                    if left > 1:
                        spans[i] = text, left-1
            carry()
            for cell in tr:
                if cell.tag not in {"th", "td"}:
                    continue
                width, height = (min(128, max(1, int(cell.get(name, "1")))) for name in ("colspan","rowspan"))
                for _ in range(width):
                    carry()
                    if height > 1:
                        spans[len(row)] = compact(cell), height-1
                    row.append(compact(cell))
            carry()
            if row:
                rows.append(row)
        lines = row_lines(title, rows, len(element.findall(".//thead/tr")) or 1)
        add(label, "\n".join([title, *lines, compact(element.find("table-wrap-foot"))]), element=element)
    for figure in root.findall(".//fig"):
        caption = compact(figure.find("caption"))
        label = compact(figure.find("label")) or figure.get("id", "Figure")
        add(f"{label} / {chart_kind(caption)}", label + " " + caption, element=figure)
    # Link supplementary records as metadata. Attachments are never fetched implicitly.
    if links is not None:
        attachments = {x.get("id") for x in root.iter() if x.tag in {"supplementary-material", "app"}}
        for source, kind, rid in dict.fromkeys(references):
            links.append({"source_section": source, "kind": kind, "target_section": targets.get(rid),
                          "target_id": redact(rid[:120]), "attachment_listed": rid in attachments})
    return sections


def pdf_layout(path):
    """Read spatial lines in column order, isolating tables and labelled figures."""
    import fitz
    pages = []
    with fitz.open(path) as pdf:
        for page in pdf:
            width = page.rect.width
            middle = width / 2
            extra, bounds = [], []
            try:
                for index, table in enumerate(page.find_tables().tables, 1):
                    rows = [[str(cell or "").replace("\n", " ") for cell in row] for row in table.extract()]
                    if len(rows) < 2 or len(rows[0]) < 2:
                        continue
                    label = f"Table p{page.number+1}.{index}"
                    lines = row_lines(label, rows)
                    if lines:
                        extra.append((label, "\n".join(lines)))
                        bounds.append(fitz.Rect(table.bbox))
            except (RuntimeError, ValueError, IndexError, AttributeError):
                pass
            lines = []
            for block in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
                for line in block.get("lines", []):
                    rect = fitz.Rect(line["bbox"])
                    if any(box.contains(rect) for box in bounds):
                        continue
                    text = "".join(s["text"] for s in line["spans"]).strip()
                    if text:
                        lines.append((rect, text))
            left = sum(rect.x1 <= middle + 4 and rect.width > width*.22 for rect,_ in lines)
            right = sum(rect.x0 >= middle - 4 and rect.width > width*.22 for rect,_ in lines)
            dual = min(left, right) >= 4
            def order(item):
                box = item[0]
                if not dual:
                    return 0, box.y0, box.x0
                if box.width > width*.6:
                    return (0 if box.y0 < page.rect.height*.25 else 3), box.y0, box.x0
                return (1 if box.x0 < middle - 4 else 2), box.y0, box.x0
            texts = [value for _, value in sorted(lines, key=order)]
            for i, value in enumerate(texts):
                label = FIGURE.match(value)
                if label:
                    caption = " ".join(texts[i:i+3])[:600]
                    extra.append((label[0] + " / " + chart_kind(caption), caption))
            pages.append(("\n".join(texts), extra, "dual" if dual else "single"))
    return pages
