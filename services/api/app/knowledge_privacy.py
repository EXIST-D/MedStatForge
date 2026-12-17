"""Local redaction of direct identifiers before indexing, retrieval and model calls."""
import re

_DIRECT = re.compile(
    r"(?<!\d)(?:\d{17}[\dXx]|(?:\+?86[- ]?)?1[3-9]\d(?:[- ]?\d){8})(?!\d)"
    r"|[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}"
    r"|(?:患者姓名|姓名|病案号|门诊号|身份证号?|住院号|病例号|患者编号|电话|手机号|"
    r"\b(?:patient\s+(?:id|name)|medical record number|mrn|phone|date of birth|dob)\b)"
    r"[ \t]*[:：=#]?[ \t]*(?:[A-Za-z]+[ \t]+[A-Za-z]+|[A-Za-z0-9.+/_-]+|[\u4e00-\u9fff·]{2,8})", re.I
)


def redact(text: str) -> str:
    return _DIRECT.sub("[已脱敏]", text)


def safe_chunk(row: dict) -> dict:
    return {k: redact(v) if k in {"text", "section", "filename"} and isinstance(v, str) else v
            for k, v in row.items()}
