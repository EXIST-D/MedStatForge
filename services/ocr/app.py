"""Bounded, local OCR microservice for low-quality pages of private PDFs."""

from __future__ import annotations

import os
from pathlib import Path

import fitz
import pytesseract
from fastapi import FastAPI, HTTPException
from PIL import Image
from pydantic import BaseModel, Field


storage_root = Path(os.getenv("STORAGE_ROOT", "/var/lib/medstatforge")).resolve()
app = FastAPI(title="MedStatForge OCR", version="1.0.0")


class OCRRequest(BaseModel):
    file_path: str = Field(min_length=1, max_length=2048)
    pages: list[int] = Field(min_length=1, max_length=50)
    language: str = Field(default="chi_sim+eng", max_length=80)


def _safe_pdf(path_text: str) -> Path:
    path = Path(path_text).resolve()
    if storage_root not in path.parents or path.suffix.lower() != ".pdf" or not path.is_file():
        raise HTTPException(status_code=422, detail="OCR 只能读取项目私有存储内的 PDF")
    if path.stat().st_size > 150 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF 超过 OCR 服务的 150MB 安全上限")
    return path


@app.get("/health")
def health() -> dict[str, object]:
    return {"status": "ok", "engine": str(pytesseract.get_tesseract_version())}


@app.post("/ocr/pdf")
def ocr_pdf(payload: OCRRequest) -> dict[str, object]:
    path = _safe_pdf(payload.file_path)
    requested = sorted(set(payload.pages))
    if any(page < 1 for page in requested):
        raise HTTPException(status_code=422, detail="PDF 页码从 1 开始")
    try:
        document = fitz.open(path)
        if any(page > document.page_count for page in requested):
            raise HTTPException(status_code=422, detail="请求的 OCR 页码超出 PDF 范围")
        result: list[dict[str, object]] = []
        for page_number in requested:
            page = document.load_page(page_number - 1)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), colorspace=fitz.csGRAY, alpha=False)
            image = Image.frombytes("L", [pix.width, pix.height], pix.samples)
            text = pytesseract.image_to_string(image, lang=payload.language, config="--psm 6")
            # The caller records only parser quality metadata in durable
            # artifacts. Text remains in its private resource/chunk storage.
            result.append({"page": page_number, "text": text, "engine": "tesseract"})
        return {"pages": result, "engine": "tesseract", "language": payload.language}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"OCR 失败：{type(exc).__name__}") from exc
    finally:
        try:
            document.close()
        except (UnboundLocalError, AttributeError):
            pass
