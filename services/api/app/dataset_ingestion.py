"""Private, deterministic normalization of research tables for the analysis runtime.

Every accepted source is parsed inside the API container and converted to one
UTF-8 CSV. The Worker therefore has one auditable input contract regardless
of whether a researcher started in Excel, SPSS, Stata, SAS, R, or a columnar
storage format. Parsers never execute macros, scripts, pickle payloads, SQL,
or source-code files.
"""

from __future__ import annotations

import csv
import gzip
import json
import sqlite3
import zipfile
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Iterator

import pandas as pd


MAX_DATASET_ROWS = 2_000_000
MAX_DATASET_COLUMNS = 2_000
MAX_NORMALIZED_BYTES = 250 * 1024 * 1024
MAX_CONTAINER_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
MAX_CONTAINER_MEMBERS = 20_000


@dataclass(frozen=True)
class DatasetFormatSpec:
    """One supported safe table family exposed through the upload API."""

    key: str
    label: str
    category: str
    suffixes: tuple[str, ...]


FORMAT_SPECS = (
    DatasetFormatSpec("delimited", "分隔文本", "文本与交换格式", (".csv", ".tsv", ".tab", ".txt", ".dat", ".psv")),
    DatasetFormatSpec("json", "JSON 记录", "文本与交换格式", (".json", ".jsonl", ".ndjson")),
    DatasetFormatSpec("spreadsheet", "电子表格", "电子表格", (".xlsx", ".xls", ".xlsm", ".xlsb", ".ods")),
    DatasetFormatSpec("columnar", "列式数据", "列式与大数据", (".parquet", ".pq", ".feather", ".arrow", ".ipc", ".orc")),
    DatasetFormatSpec("spss", "SPSS", "统计软件", (".sav", ".zsav", ".por")),
    DatasetFormatSpec("stata", "Stata", "统计软件", (".dta",)),
    DatasetFormatSpec("sas", "SAS", "统计软件", (".sas7bdat", ".s7bdat", ".xpt")),
    DatasetFormatSpec("r", "R 数据", "统计软件", (".rds", ".rda", ".rdata")),
    DatasetFormatSpec("weka", "Weka ARFF", "统计软件", (".arff",)),
    DatasetFormatSpec("database", "SQLite", "数据库与结构化网页", (".sqlite", ".sqlite3", ".db")),
    DatasetFormatSpec("web", "HTML/XML", "数据库与结构化网页", (".html", ".htm", ".xml")),
    DatasetFormatSpec("avro", "Apache Avro", "列式与大数据", (".avro",)),
)

SUPPORTED_DATASET_SUFFIXES = frozenset(suffix for spec in FORMAT_SPECS for suffix in spec.suffixes)
GZIP_COMPRESSIBLE_SUFFIXES = frozenset({".csv", ".tsv", ".tab", ".txt", ".dat", ".psv", ".json", ".jsonl", ".ndjson"})


class DatasetFormatError(ValueError):
    """A user-correctable source error; data columns are never guessed."""


@dataclass(frozen=True)
class NormalizedDataset:
    source_format: str
    csv_content: str
    source_name: str | None = None


def dataset_format_catalog() -> list[dict[str, object]]:
    """Return a UI-safe format catalog; it contains no parser internals or data."""
    return [
        {"key": spec.key, "label": spec.label, "category": spec.category, "extensions": list(spec.suffixes)}
        for spec in FORMAT_SPECS
    ]


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DatasetFormatError("无法识别文本数据编码")


def _text_value(value: Any) -> str:
    """Write scalar data values without retaining a row-level side channel."""
    if value is None:
        return ""
    try:
        missing = pd.isna(value)
        if isinstance(missing, bool) and missing:
            return ""
    except (TypeError, ValueError):
        pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except (TypeError, ValueError):
            pass
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _rows_to_csv(
    headers: Iterable[Any], rows: Iterable[Iterable[Any]], *, source_format: str, source_name: str | None = None,
) -> NormalizedDataset:
    normalized_headers = [str(value).strip() if value is not None else "" for value in headers]
    if not normalized_headers or any(not value for value in normalized_headers):
        raise DatasetFormatError("数据必须包含非空表头")
    if len(normalized_headers) > MAX_DATASET_COLUMNS:
        raise DatasetFormatError(f"数据列数超过 {MAX_DATASET_COLUMNS} 列安全上限")
    if len(set(normalized_headers)) != len(normalized_headers):
        raise DatasetFormatError("数据表头不能重复")
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(normalized_headers)
    count = 0
    for row in rows:
        count += 1
        if count > MAX_DATASET_ROWS:
            raise DatasetFormatError(f"数据行数超过 {MAX_DATASET_ROWS:,} 行安全上限")
        values = list(row)
        if len(values) != len(normalized_headers):
            raise DatasetFormatError("数据行字段数与表头不一致")
        writer.writerow([_text_value(value) for value in values])
        if output.tell() > MAX_NORMALIZED_BYTES:
            raise DatasetFormatError("规范化后的数据超过 250MB 安全上限")
    return NormalizedDataset(source_format=source_format, csv_content=output.getvalue(), source_name=source_name)


def _frame_to_dataset(frame: pd.DataFrame, *, source_format: str, source_name: str | None = None) -> NormalizedDataset:
    if not isinstance(frame, pd.DataFrame):
        raise DatasetFormatError("所选内容不是可盘点的二维数据表")
    if len(frame.index) > MAX_DATASET_ROWS:
        raise DatasetFormatError(f"数据行数超过 {MAX_DATASET_ROWS:,} 行安全上限")
    return _rows_to_csv(frame.columns.tolist(), frame.itertuples(index=False, name=None), source_format=source_format, source_name=source_name)


def _select_frame(frames: Mapping[str, pd.DataFrame], *, source_format: str, source_name: str | None) -> tuple[str, pd.DataFrame]:
    usable = {str(name): frame for name, frame in frames.items() if isinstance(frame, pd.DataFrame)}
    if not usable:
        raise DatasetFormatError(f"{source_format.upper()} 中没有可读取的二维数据表")
    if source_name:
        frame = usable.get(source_name)
        if frame is None:
            options = "、".join(sorted(usable)[:20])
            raise DatasetFormatError(f"未找到数据表“{source_name}”；可选：{options}")
        return source_name, frame
    if len(usable) == 1:
        name, frame = next(iter(usable.items()))
        return name, frame
    options = "、".join(sorted(usable)[:20])
    raise DatasetFormatError(f"{source_format.upper()} 包含多个数据表，请填写“工作表/数据表名称”后重试；可选：{options}")


def _check_zip_container(raw: bytes, *, source_format: str) -> None:
    """Reject decompression bombs before passing OOXML/ODS bytes to a parser."""
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            members = archive.infolist()
            expanded = sum(item.file_size for item in members)
    except (zipfile.BadZipFile, OSError) as exc:
        raise DatasetFormatError(f"{source_format.upper()} 文件不是有效的压缩工作簿") from exc
    if len(members) > MAX_CONTAINER_MEMBERS or expanded > MAX_CONTAINER_UNCOMPRESSED_BYTES:
        raise DatasetFormatError(f"{source_format.upper()} 解压后的内容超过安全上限")


def _delimited(raw: bytes, suffix: str, *, source_format: str) -> NormalizedDataset:
    content = _decode(raw)
    try:
        if suffix in {".tsv", ".tab"}:
            dialect = csv.excel_tab
        elif suffix == ".psv":
            dialect = csv.excel
            dialect.delimiter = "|"
        else:
            dialect = csv.Sniffer().sniff(content[:64_000], delimiters=",;\t|")
    except csv.Error as exc:
        raise DatasetFormatError("无法可靠识别分隔符；请将 DAT/TXT 保存为 CSV 或 TSV 后重试") from exc
    reader = csv.reader(StringIO(content), dialect)
    try:
        headers = next(reader)
    except StopIteration as exc:
        raise DatasetFormatError("数据文件不能为空") from exc
    if len(headers) < 2:
        raise DatasetFormatError("无法可靠识别分隔符；数据至少需要一行表头和一列以上字段")
    return _rows_to_csv(headers, reader, source_format=source_format)


def _records_to_dataset(records: Iterable[Mapping[str, Any]], *, source_format: str) -> NormalizedDataset:
    values = list(records)
    if not values or any(not isinstance(item, Mapping) for item in values):
        raise DatasetFormatError(f"{source_format.upper()} 必须包含对象型记录")
    headers = list(dict.fromkeys(str(key) for item in values for key in item))
    return _rows_to_csv(headers, ([item.get(key) for key in headers] for item in values), source_format=source_format)


def _json_rows(raw: bytes, *, source_format: str) -> NormalizedDataset:
    text = _decode(raw)
    try:
        values = [json.loads(line) for line in text.splitlines() if line.strip()] if source_format in {"jsonl", "ndjson"} else json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetFormatError("JSON 数据无法解析") from exc
    if isinstance(values, dict) and isinstance(values.get("data"), list):
        values = values["data"]
    if not isinstance(values, list):
        raise DatasetFormatError("JSON/JSONL 必须是由对象记录组成的数组")
    return _records_to_dataset(values, source_format=source_format)


def _spreadsheet(raw: bytes, suffix: str, *, source_name: str | None) -> NormalizedDataset:
    if suffix in {".xlsx", ".xlsm", ".xlsb", ".ods"}:
        _check_zip_container(raw, source_format=suffix.removeprefix("."))
    try:
        # Calamine is a read-only Rust parser and does not run workbook macros.
        sheets = pd.read_excel(BytesIO(raw), sheet_name=None, dtype=object, engine="calamine")
    except Exception as calamine_error:
        fallback = {".xlsx": "openpyxl", ".xlsm": "openpyxl", ".xls": "xlrd", ".xlsb": "pyxlsb", ".ods": "odf"}.get(suffix)
        if fallback is None:
            raise DatasetFormatError("未找到兼容的电子表格解析器") from calamine_error
        try:
            sheets = pd.read_excel(BytesIO(raw), sheet_name=None, dtype=object, engine=fallback)
        except Exception as exc:
            raise DatasetFormatError("电子表格无法读取；请确认文件未加密、未损坏且包含表头") from exc
    name, frame = _select_frame(sheets, source_format=suffix.removeprefix("."), source_name=source_name)
    return _frame_to_dataset(frame, source_format=suffix.removeprefix("."), source_name=name)


def _columnar(raw: bytes, suffix: str, *, source_format: str) -> NormalizedDataset:
    try:
        import pyarrow as pa
        import pyarrow.feather as feather
        import pyarrow.ipc as ipc
        import pyarrow.orc as orc
        import pyarrow.parquet as parquet

        if suffix in {".parquet", ".pq"}:
            table = parquet.read_table(pa.BufferReader(raw))
        elif suffix == ".feather":
            table = feather.read_table(pa.BufferReader(raw))
        elif suffix == ".orc":
            table = orc.ORCFile(pa.BufferReader(raw)).read()
        else:
            try:
                table = ipc.open_file(pa.BufferReader(raw)).read_all()
            except pa.ArrowInvalid:
                table = ipc.open_stream(pa.BufferReader(raw)).read_all()
        frame = table.to_pandas()
    except DatasetFormatError:
        raise
    except Exception as exc:
        raise DatasetFormatError(f"{source_format.upper()} 文件无法读取") from exc
    return _frame_to_dataset(frame, source_format=source_format)


@contextmanager
def _temporary_source(raw: bytes, suffix: str) -> Iterator[str]:
    """Some vendor readers require a path; it lives only for this request."""
    temporary = NamedTemporaryFile(suffix=suffix, delete=False)
    path = temporary.name
    try:
        temporary.write(raw)
        temporary.close()
        yield path
    finally:
        Path(path).unlink(missing_ok=True)


def _statistical_package(raw: bytes, suffix: str, *, source_name: str | None) -> NormalizedDataset:
    readers = {
        ".sav": "read_sav", ".zsav": "read_sav", ".por": "read_por", ".dta": "read_dta",
        ".sas7bdat": "read_sas7bdat", ".s7bdat": "read_sas7bdat", ".xpt": "read_xport",
    }
    try:
        import pyreadstat

        with _temporary_source(raw, suffix) as path:
            frame, _metadata = getattr(pyreadstat, readers[suffix])(path)
    except Exception as exc:
        raise DatasetFormatError(f"{suffix.removeprefix('.').upper()} 文件无法读取；请确认文件未加密或损坏") from exc
    if source_name:
        raise DatasetFormatError(f"{suffix.removeprefix('.').upper()} 是单表格式，不需要填写“工作表/数据表名称”")
    return _frame_to_dataset(frame, source_format=suffix.removeprefix("."))


def _r_dataset(raw: bytes, suffix: str, *, source_name: str | None) -> NormalizedDataset:
    try:
        import pyreadr

        with _temporary_source(raw, suffix) as path:
            frames = {str(name): frame for name, frame in pyreadr.read_r(path).items()}
    except Exception as exc:
        raise DatasetFormatError("R 数据文件无法读取；仅支持 R data.frame / tibble 对象") from exc
    name, frame = _select_frame(frames, source_format=suffix.removeprefix("."), source_name=source_name)
    return _frame_to_dataset(frame, source_format=suffix.removeprefix("."), source_name=name)


def _arff(raw: bytes) -> NormalizedDataset:
    try:
        import arff

        document = arff.load(StringIO(_decode(raw)))
        headers = [name for name, _kind in document["attributes"]]
        rows = document["data"]
    except Exception as exc:
        raise DatasetFormatError("ARFF 文件无法读取") from exc
    return _rows_to_csv(headers, rows, source_format="arff")


def _sqlite(raw: bytes, suffix: str, *, source_name: str | None) -> NormalizedDataset:
    try:
        with _temporary_source(raw, suffix) as path:
            connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                connection.execute("PRAGMA query_only = ON")
                names = [str(row[0]) for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )]
                frames = {
                    name: pd.read_sql_query(f'SELECT * FROM "{name.replace(chr(34), chr(34) * 2)}"', connection)
                    for name in names
                }
            finally:
                connection.close()
    except DatasetFormatError:
        raise
    except Exception as exc:
        raise DatasetFormatError("SQLite 数据库无法读取") from exc
    name, frame = _select_frame(frames, source_format="sqlite", source_name=source_name)
    return _frame_to_dataset(frame, source_format="sqlite", source_name=name)


def _structured_web(raw: bytes, suffix: str, *, source_name: str | None) -> NormalizedDataset:
    try:
        if suffix == ".xml":
            frame = pd.read_xml(BytesIO(raw), parser="etree")
            if source_name:
                raise DatasetFormatError("XML 是单表格式，不需要填写“工作表/数据表名称”")
            return _frame_to_dataset(frame, source_format="xml")
        tables = pd.read_html(StringIO(_decode(raw)), displayed_only=False)
    except DatasetFormatError:
        raise
    except Exception as exc:
        raise DatasetFormatError(f"{suffix.removeprefix('.').upper()} 中没有可读取的数据表") from exc
    name, frame = _select_frame({f"table_{index + 1}": table for index, table in enumerate(tables)}, source_format="html", source_name=source_name)
    return _frame_to_dataset(frame, source_format="html", source_name=name)


def _avro(raw: bytes) -> NormalizedDataset:
    try:
        from fastavro import reader

        return _records_to_dataset(list(reader(BytesIO(raw))), source_format="avro")
    except DatasetFormatError:
        raise
    except Exception as exc:
        raise DatasetFormatError("Avro 文件无法读取") from exc


def _decompress_gzip(raw: bytes) -> bytes:
    output = bytearray()
    try:
        with gzip.GzipFile(fileobj=BytesIO(raw)) as source:
            while chunk := source.read(1024 * 1024):
                output.extend(chunk)
                if len(output) > MAX_NORMALIZED_BYTES:
                    raise DatasetFormatError("GZIP 解压后的内容超过 250MB 安全上限")
    except DatasetFormatError:
        raise
    except OSError as exc:
        raise DatasetFormatError("GZIP 数据文件无法读取") from exc
    return bytes(output)


def _source_details(filename: str, raw: bytes) -> tuple[bytes, str, str]:
    suffixes = [suffix.lower() for suffix in Path(filename).suffixes]
    if suffixes[-1:] == [".gz"] and len(suffixes) >= 2 and suffixes[-2] in GZIP_COMPRESSIBLE_SUFFIXES:
        base = suffixes[-2]
        return _decompress_gzip(raw), base, f"{base.removeprefix('.')}.gz"
    suffix = suffixes[-1] if suffixes else ""
    return raw, suffix, suffix.removeprefix(".")


def normalize_dataset(raw: bytes, filename: str, *, source_name: str | None = None) -> NormalizedDataset:
    """Normalize one supported source file to UTF-8 CSV, retaining no row metadata."""
    payload, suffix, source_format = _source_details(filename, raw)
    if suffix not in SUPPORTED_DATASET_SUFFIXES:
        supported = "CSV/TSV、Excel、Parquet/Feather、SPSS/Stata/SAS、R、ARFF、SQLite、HTML/XML、Avro"
        raise DatasetFormatError(f"暂不支持 {suffix or '无扩展名'} 数据文件；当前支持 {supported}")
    clean_source_name = source_name.strip() if source_name and source_name.strip() else None
    if suffix in {".csv", ".tsv", ".tab", ".txt", ".dat", ".psv"}:
        return _delimited(payload, suffix, source_format=source_format)
    if suffix in {".json", ".jsonl", ".ndjson"}:
        return _json_rows(payload, source_format=source_format)
    if suffix in {".xlsx", ".xls", ".xlsm", ".xlsb", ".ods"}:
        return _spreadsheet(payload, suffix, source_name=clean_source_name)
    if suffix in {".parquet", ".pq", ".feather", ".arrow", ".ipc", ".orc"}:
        return _columnar(payload, suffix, source_format=source_format)
    if suffix in {".sav", ".zsav", ".por", ".dta", ".sas7bdat", ".s7bdat", ".xpt"}:
        return _statistical_package(payload, suffix, source_name=clean_source_name)
    if suffix in {".rds", ".rda", ".rdata"}:
        return _r_dataset(payload, suffix, source_name=clean_source_name)
    if suffix == ".arff":
        return _arff(payload)
    if suffix in {".sqlite", ".sqlite3", ".db"}:
        return _sqlite(payload, suffix, source_name=clean_source_name)
    if suffix in {".html", ".htm", ".xml"}:
        return _structured_web(payload, suffix, source_name=clean_source_name)
    if suffix == ".avro":
        return _avro(payload)
    raise DatasetFormatError("该数据格式尚未配置解析器")
