"""Local-only multimodal inspection service for MedStatForge.

No image bytes leave Docker.  The service is path-based and only accepts a
read-only project-data mount; upstream applications receive structured,
sanitised OCR/caption/tag evidence rather than image contents or hidden model
reasoning.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
import pytesseract
from fastapi import FastAPI, HTTPException
from PIL import Image, ImageStat
from pydantic import BaseModel, Field


storage_root = Path(os.getenv("STORAGE_ROOT", "/var/lib/medstatforge")).resolve()
app = FastAPI(title="MedStatForge local vision", version="1.0.0")
_model_lock = threading.Lock()
_captioner = None
_classifier = None
_model_errors: dict[str, str] = {}
_model_attempted: set[str] = set()

_IDENTITY_NUMBER = re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_MEDICAL_IDENTIFIER = re.compile(r"(?:姓名|病案号|住院号|门诊号|身份证|患者(?:姓名|编号)?|病例号)\s*[:：]?\s*[^\n,，;；]{1,80}", re.I)

_CANDIDATES = [
    ("flow chart", "流程图", "scene"), ("network graph", "网络图", "scene"),
    ("line chart", "折线图", "object"), ("bar chart", "柱状图", "object"),
    ("scatter plot", "散点图", "object"), ("table", "表格", "object"),
    ("microscopy image", "显微图像", "scene"), ("radiology image", "医学影像", "scene"),
    ("clinical photograph", "临床照片", "scene"), ("document scan", "文档扫描图", "scene"),
]


class AnalyzeRequest(BaseModel):
    file_path: str = Field(min_length=1, max_length=2048)
    mode: Literal["privacy", "describe"] = "describe"


def _safe_image(value: str) -> Path:
    path = Path(value).resolve()
    if storage_root not in path.parents or not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(status_code=422, detail="视觉服务只能读取项目私有存储内的标准化图片")
    if path.stat().st_size > 40 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="图片超过视觉服务的 40MB 安全上限")
    return path


def _ocr(image: Image.Image) -> tuple[str, float]:
    try:
        data = pytesseract.image_to_data(image, lang="chi_sim+eng", config="--psm 6", output_type=pytesseract.Output.DICT)
        pieces = [str(value).strip() for value in data.get("text", []) if str(value).strip()]
        confidence = [float(value) for value in data.get("conf", []) if str(value).replace(".", "", 1).lstrip("-").isdigit() and float(value) >= 0]
        return " ".join(pieces)[:12_000], round((sum(confidence) / len(confidence) / 100) if confidence else 0.0, 3)
    except Exception:
        return "", 0.0


def _face_and_qr(image: Image.Image) -> tuple[int, bool]:
    matrix = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    faces = 0
    try:
        classifier = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        faces = len(classifier.detectMultiScale(cv2.cvtColor(matrix, cv2.COLOR_BGR2GRAY), scaleFactor=1.1, minNeighbors=5, minSize=(30, 30)))
    except Exception:
        pass
    try:
        value, _points, _ = cv2.QRCodeDetector().detectAndDecode(matrix)
        return int(faces), bool(value)
    except Exception:
        return int(faces), False


def _privacy(text: str, face_count: int, qr_detected: bool) -> dict[str, object]:
    reasons: list[str] = []
    if _IDENTITY_NUMBER.search(text): reasons.append("identity_number")
    if _PHONE.search(text): reasons.append("phone_number")
    if _EMAIL.search(text): reasons.append("email_address")
    if _MEDICAL_IDENTIFIER.search(text): reasons.append("medical_identifier")
    if face_count: reasons.append("face_detected")
    if qr_detected: reasons.append("qr_code_detected")
    return {"status": "requires_review" if reasons else "low_risk", "reasons": sorted(set(reasons)), "face_count": face_count, "qr_detected": qr_detected, "ocr_character_count": len(text)}


def _load_captioner():
    global _captioner
    if _captioner is not None or "caption" in _model_attempted or os.getenv("VISION_MODEL_ENABLED", "true").lower() != "true": return _captioner
    with _model_lock:
        if _captioner is not None or "caption" in _model_attempted: return _captioner
        _model_attempted.add("caption")
        try:
            from transformers import pipeline
            model_id = os.getenv("VISION_CAPTION_MODEL", "Salesforce/blip-image-captioning-base")
            allow_download = os.getenv("VISION_ALLOW_MODEL_DOWNLOAD", "false").lower() == "true"
            try:
                _captioner = pipeline("image-to-text", model=model_id, local_files_only=not allow_download)
            except OSError:
                if not allow_download:
                    raise
                # The Docker image already carries ModelScope for BGE-M3.
                # Use its resumable domestic mirror only as a local model-file
                # source; inference still happens entirely in this container.
                from modelscope import snapshot_download
                local_dir = snapshot_download(
                    model_id, cache_dir=os.getenv("MODELSCOPE_CACHE", "/models/modelscope"),
                    # Transformers serves the PyTorch checkpoint in this
                    # CPU image; downloading an equally large TF checkpoint
                    # only delays the first private document unnecessarily.
                    ignore_patterns=["tf_model.h5", "*.onnx", "*.msgpack"],
                )
                _captioner = pipeline("image-to-text", model=local_dir)
        except Exception as exc:
            # With downloads deliberately disabled, a missing local cache is
            # expected operational state rather than a vision failure.  The
            # deterministic structural description below remains available;
            # expose only genuine provisioning/inference faults to operators.
            if os.getenv("VISION_ALLOW_MODEL_DOWNLOAD", "false").lower() == "true":
                _model_errors["caption"] = type(exc).__name__
    return _captioner


def _load_classifier():
    global _classifier
    if _classifier is not None or "classifier" in _model_attempted or os.getenv("VISION_MODEL_ENABLED", "true").lower() != "true": return _classifier
    with _model_lock:
        if _classifier is not None or "classifier" in _model_attempted: return _classifier
        _model_attempted.add("classifier")
        try:
            from transformers import pipeline
            model_id = os.getenv("VISION_CLASSIFIER_MODEL", "openai/clip-vit-base-patch32")
            allow_download = os.getenv("VISION_ALLOW_MODEL_DOWNLOAD", "false").lower() == "true"
            try:
                _classifier = pipeline("zero-shot-image-classification", model=model_id, local_files_only=not allow_download)
            except OSError:
                if not allow_download:
                    raise
                from modelscope import snapshot_download
                local_dir = snapshot_download(
                    model_id, cache_dir=os.getenv("MODELSCOPE_CACHE", "/models/modelscope"),
                    ignore_patterns=["tf_model.h5", "*.onnx", "*.msgpack"],
                )
                _classifier = pipeline("zero-shot-image-classification", model=local_dir)
        except Exception as exc:
            if os.getenv("VISION_ALLOW_MODEL_DOWNLOAD", "false").lower() == "true":
                _model_errors["classifier"] = type(exc).__name__
    return _classifier


def _baseline_tags(image: Image.Image) -> tuple[list[dict[str, object]], list[dict[str, object]], str]:
    width, height = image.size
    variance = float(ImageStat.Stat(image.convert("L").resize((min(160, width), min(160, height)))).var[0])
    orientation = "横向" if width > height * 1.15 else "纵向" if height > width * 1.15 else "近方形"
    objects = [{"text": "文档图像", "confidence": 0.55}]
    scenes = [{"text": "研究文献插图", "confidence": 0.55}]
    if variance > 700:
        objects.append({"text": "可能包含线条或图形元素", "confidence": 0.4})
    return objects, scenes, f"一张{orientation}文档图像（{width}×{height} 像素）；请结合页码与正文核查其研究含义。"


def _describe(image: Image.Image) -> tuple[dict[str, object], list[dict[str, object]], list[dict[str, object]], str]:
    objects, scenes, fallback = _baseline_tags(image)
    caption = {"text": fallback, "confidence": 0.35}
    captioner = _load_captioner()
    if captioner is not None:
        try:
            value = captioner(image, max_new_tokens=64)
            text = str(value[0].get("generated_text") or "").strip() if value else ""
            if text:
                caption = {"text": text[:800], "confidence": 0.65}
        except Exception as exc:
            _model_errors["caption_inference"] = type(exc).__name__
    classifier = _load_classifier()
    if classifier is not None:
        try:
            labels = [item[0] for item in _CANDIDATES]
            outcomes = classifier(image, candidate_labels=labels)
            for outcome in outcomes[:3]:
                label = str(outcome.get("label") or ""); score = float(outcome.get("score") or 0)
                matched = next((item for item in _CANDIDATES if item[0] == label), None)
                if matched and score >= 0.18:
                    target = scenes if matched[2] == "scene" else objects
                    target.append({"text": matched[1], "confidence": round(score, 3)})
        except Exception as exc:
            _model_errors["classifier_inference"] = type(exc).__name__
    model_status = "model_enriched" if captioner is not None or classifier is not None else "structural_fallback"
    return caption, objects, scenes, model_status


@app.get("/health")
def health() -> dict[str, object]:
    downloads_enabled = os.getenv("VISION_ALLOW_MODEL_DOWNLOAD", "false").lower() == "true"
    return {
        "status": "ok",
        "privacy": "local_ocr_face_qr",
        "caption": "local_transformers_lazy",
        "model_runtime": "model_enriched" if _captioner is not None or _classifier is not None else "structural_fallback",
        "model_downloads": "enabled" if downloads_enabled else "local_cache_only",
        "model_errors": _model_errors,
    }


@app.post("/analyze")
def analyze(payload: AnalyzeRequest) -> dict[str, object]:
    path = _safe_image(payload.file_path)
    try:
        image = Image.open(path); image.load(); image = image.convert("RGB")
        text, ocr_confidence = _ocr(image)
        face_count, qr_detected = _face_and_qr(image)
        privacy = _privacy(text, face_count, qr_detected)
        response: dict[str, object] = {
            "processor": {"name": "medstatforge-local-vision", "version": "v1", "model_status": "local"},
            "privacy": privacy, "ocr": {"text": text, "confidence": ocr_confidence},
        }
        if payload.mode == "privacy" or privacy["status"] == "requires_review":
            return response
        caption, objects, scenes, model_status = _describe(image)
        response["processor"] = {"name": "medstatforge-local-vision", "version": "v1", "model_status": model_status}
        response.update({"caption": caption, "object_tags": objects, "scene_tags": scenes})
        return response
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"本地图像分析失败：{type(exc).__name__}") from exc
