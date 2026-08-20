"""Privacy-preserving dataset and evidence profile builders."""

from __future__ import annotations

import csv
import re
from io import StringIO


def csv_profile(content: str) -> dict[str, object]:
    """Return aggregate-only metadata.  Never retain row values in the profile."""
    reader = csv.DictReader(StringIO(content))
    if not reader.fieldnames:
        raise ValueError("CSV 必须包含表头")
    rows = list(reader)
    variables = []
    for name in reader.fieldnames:
        missing_n = sum(not (row.get(name) or "").strip() for row in rows)
        variables.append({"name": name, "missing_n": missing_n, "missing_pct": round(missing_n / len(rows) * 100, 2) if rows else 0})
    return {"rows": len(rows), "columns": len(reader.fieldnames), "variables": variables}


def method_profile(resource_id: str, chunks: list[dict[str, str]]) -> dict[str, object]:
    """Conservative rule-based bootstrap for the Method Agent evidence contract.

    This is intentionally an evidence extractor, not a classifier that fills
    gaps.  It reports only the common design/sample/variable statements that
    appear explicitly in the supplied method chunks; any absent field remains
    unknown for later human or model review.
    """
    labels = {
        "logistic": "logistic_regression",
        "cox": "cox_regression",
        "survival": "survival_analysis",
        "imputation": "missing_data",
        "missing": "missing_data",
        "mixed": "mixed_effects",
        "anova": "group_comparison",
        "regression": "regression",
    }
    methods: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    source_text = "\n".join(str(chunk.get("text", "")) for chunk in chunks)
    lowered_source = source_text.lower()
    design_patterns = (
        (r"\bretrospective\s+cohort\b", "retrospective cohort"),
        (r"\bprospective\s+cohort\b", "prospective cohort"),
        (r"\bcross[ -]?sectional\b", "cross-sectional"),
        (r"\bcase[ -]?control\b", "case-control"),
        (r"\b(?:randomi[sz]ed|randomized controlled)\b", "randomized controlled trial"),
        (r"回顾性[队列研究]*", "retrospective cohort"),
        (r"前瞻性[队列研究]*", "prospective cohort"),
        (r"横断面", "cross-sectional"),
        (r"病例对照", "case-control"),
        (r"随机对照", "randomized controlled trial"),
    )
    study_design = next((label for pattern, label in design_patterns if re.search(pattern, lowered_source, re.IGNORECASE)), None)
    sample_match = re.search(r"\b(?:n\s*=|included|enrolled|recruited)\s*(\d{2,7})\b|纳入\s*(\d{2,7})\s*(?:例|名|人)?", source_text, re.IGNORECASE)
    sample_size = int(next((item for item in sample_match.groups() if item), "0")) if sample_match else None
    variables: list[dict[str, str]] = []
    variable_patterns = (
        (r"(?:primary\s+)?outcome\s+(?:was|is)\s+([A-Za-z_][A-Za-z0-9_]*)", "outcome"),
        (r"(?:主要)?结局(?:变量)?(?:为|是)\s*([A-Za-z_][A-Za-z0-9_]*)", "outcome"),
        (r"([A-Za-z_][A-Za-z0-9_]*)\s+(?:was|were)\s+adjusted\s+(?:as\s+)?(?:a\s+)?covariate", "covariate"),
        (r"调整(?:了|的)?(?:协变量)?\s*([A-Za-z_][A-Za-z0-9_]*)", "covariate"),
    )
    for pattern, role in variable_patterns:
        for match in re.finditer(pattern, source_text, re.IGNORECASE):
            name = match.group(1).strip()
            if name and not any(item["name"].lower() == name.lower() and item["role"] == role for item in variables):
                variables.append({"name": name, "role": role})
    missing_data_strategy = "multiple imputation" if "imputation" in lowered_source or "多重插补" in source_text else None
    for chunk in chunks:
        for raw_sentence in chunk["text"].replace("\n", " ").split("."):
            sentence = raw_sentence.strip()
            found = [label for needle, label in labels.items() if needle in sentence.lower()]
            if not found:
                continue
            key = (found[0], sentence.lower())
            if key in seen:
                continue
            seen.add(key)
            methods.append({
                "label": found[0],
                "excerpt": sentence + ".",
                "citation": {"resource_id": resource_id, "section": chunk["section"], "chunk_id": chunk.get("id")},
            })
    return {
        "resource_id": resource_id,
        "methods": methods,
        "study_design": study_design,
        "sample_size": sample_size,
        "variables": variables,
        "missing_data_strategy": missing_data_strategy,
        "status": "completed",
    }
