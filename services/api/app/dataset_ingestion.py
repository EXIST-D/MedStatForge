"""Deterministic, private dataset normalization for the analysis runtime."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


SUPPORTED_DATASET_SUFFIXES = {".csv", ".tsv", ".txt", ".dat", ".xlsx", ".json", ".jsonl"}


class DatasetFormatError(ValueError):
    """A user-correctable input format error; never fall back to guessed columns."""


@dataclass(frozen=True)
class NormalizedDataset:
    source_format: str
    csv_content: str


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DatasetFormatError("无法识别文本数据编码")


def _rows_to_csv(headers: list[Any], rows: list[list[Any]], *, source_format: str) -> NormalizedDataset:
    normalized_headers = [str(value).strip() if value is not None else "" for value in headers]
    if not normalized_headers or any(not value for value in normalized_headers):
        raise DatasetFormatError("数据必须包含非空表头")
    if len(set(normalized_headers)) != len(normalized_headers):
        raise DatasetFormatError("数据表头不能重复")
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(normalized_headers)
    for row in rows:
        values = list(row)[:len(normalized_headers)] + [None] * max(0, len(normalized_headers) - len(row))
        writer.writerow(["" if value is None else str(value) for value in values])
    return NormalizedDataset(source_format=source_format, csv_content=output.getvalue())


def _delimited(raw: bytes, suffix: str) -> NormalizedDataset:
    content = _decode(raw)
    try:
        if suffix == ".tsv":
            dialect = csv.excel_tab
        elif suffix == ".csv":
            dialect = csv.Sniffer().sniff(content[:64_000], delimiters=",;\t|")
        else:
            dialect = csv.Sniffer().sniff(content[:64_000], delimiters=",;\t|")
    except csv.Error as exc:
        raise DatasetFormatError("无法可靠识别分隔符；请将 DAT/TXT 保存为 CSV 或 TSV 后重试") from exc
    rows = list(csv.reader(StringIO(content), dialect))
    if len(rows) < 2 or len(rows[0]) < 2:
        raise DatasetFormatError("无法可靠识别分隔符；数据至少需要一行表头和一列以上字段")
    width = len(rows[0])
    if any(len(row) != width for row in rows[1:]):
        raise DatasetFormatError("分隔文本的字段数不一致，请先检查引号和分隔符")
    return _rows_to_csv(rows[0], rows[1:], source_format=suffix.removeprefix("."))


def _json_rows(raw: bytes, suffix: str) -> NormalizedDataset:
    text = _decode(raw)
    try:
        values = [json.loads(line) for line in text.splitlines() if line.strip()] if suffix == ".jsonl" else json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetFormatError("JSON 数据无法解析") from exc
    if isinstance(values, dict) and isinstance(values.get("data"), list):
        values = values["data"]
    if not isinstance(values, list) or not values or any(not isinstance(item, dict) for item in values):
        raise DatasetFormatError("JSON/JSONL 必须是由对象记录组成的数组")
    headers = list(dict.fromkeys(key for item in values for key in item))
    return _rows_to_csv(headers, [[item.get(key) for key in headers] for item in values], source_format=suffix.removeprefix("."))


def _xlsx(raw: bytes) -> NormalizedDataset:
    try:
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        sheet = next((item for item in workbook.worksheets if item.max_row), None)
        if sheet is None:
            raise DatasetFormatError("Excel 工作簿中没有可读取的工作表")
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    except DatasetFormatError:
        raise
    except Exception as exc:  # openpyxl has several format-specific exceptions.
        raise DatasetFormatError("Excel 文件无法读取；请确认不是受密码保护或损坏的工作簿") from exc
    return _rows_to_csv(rows[0] if rows else [], rows[1:], source_format="xlsx")


def normalize_dataset(raw: bytes, filename: str) -> NormalizedDataset:
    """Normalize supported source files to UTF-8 CSV without retaining rows in metadata."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_DATASET_SUFFIXES:
        supported = "CSV、TSV、TXT、DAT、XLSX、JSON、JSONL"
        raise DatasetFormatError(f"暂不支持 {suffix or '无扩展名'} 数据文件；当前支持 {supported}")
    if suffix == ".xlsx":
        return _xlsx(raw)
    if suffix in {".json", ".jsonl"}:
        return _json_rows(raw, suffix)
    return _delimited(raw, suffix)
