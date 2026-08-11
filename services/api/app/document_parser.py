"""Type-aware extraction and section-aware chunks for private research resources."""
from __future__ import annotations
from pathlib import Path
import re

SECTION = re.compile(r"^(abstract|introduction|methods?|materials and methods|statistical analysis|results?|discussion|conclusion|参考文献|方法|统计学方法|结果|讨论)\s*$", re.I)

def extract(path: Path) -> str:
    suffix=path.suffix.lower()
    if suffix in {'.txt','.md','.py','.r','.csv'}: return path.read_text(encoding='utf-8',errors='replace')
    if suffix=='.pdf':
        from pypdf import PdfReader
        return '\n'.join(page.extract_text() or '' for page in PdfReader(str(path)).pages)
    if suffix=='.docx':
        from docx import Document
        return '\n'.join(p.text for p in Document(str(path)).paragraphs)
    if suffix=='.xlsx':
        from openpyxl import load_workbook
        book=load_workbook(path,read_only=True,data_only=True)
        return '\n'.join(' '.join(map(str,row)) for ws in book.worksheets for row in ws.iter_rows(values_only=True) if any(v is not None for v in row))
    raise ValueError(f'unsupported resource type: {suffix}')

def section_chunks(text:str, size:int=1200)->list[dict[str,str]]:
    section='unclassified'; chunks=[]; buffer=[]
    for line in text.splitlines():
        if SECTION.match(line.strip()):
            if buffer: chunks.extend(_split('\n'.join(buffer),section,size)); buffer=[]
            section=line.strip(); continue
        buffer.append(line)
    if buffer: chunks.extend(_split('\n'.join(buffer),section,size))
    return chunks

def _split(text:str,section:str,size:int)->list[dict[str,str]]:
    return [{'section':section,'text':text[i:i+size]} for i in range(0,len(text),size) if text[i:i+size].strip()]
