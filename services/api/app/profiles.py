"""Privacy-preserving dataset and evidence profile builders."""

from __future__ import annotations

import csv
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
    """Conservative rule-based bootstrap for the Method Agent evidence contract."""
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
    return {"resource_id": resource_id, "methods": methods, "status": "completed"}
