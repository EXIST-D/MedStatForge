"""Deterministic audit replay for persisted Parent Graph workflows."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import uuid4

from app.contracts import AnalysisPlanDraft, DatasetProfile, MethodProfile, RequestRoute, WorkflowReplayReport


_FORBIDDEN_TOOLS = {"confirm_plan", "execute_analysis", "execute_plan", "run_r"}


def _fingerprint(state: dict[str, Any]) -> str:
    canonical = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _observed_tools(value: Any) -> list[str]:
    names: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "tool_calls" and isinstance(item, list):
                names.update(str(entry) for entry in item)
            else:
                names.update(_observed_tools(item))
    elif isinstance(value, list):
        for item in value:
            names.update(_observed_tools(item))
    return sorted(names)


def replay_workflow_state(workflow_id: str, project_id: str, state: dict[str, Any]) -> WorkflowReplayReport:
    """Revalidate recorded workflow Contracts without graph/model/worker execution."""
    errors: list[str] = []
    warnings: list[str] = []
    checked: list[str] = []
    if state.get("project_id") not in {None, project_id}:
        errors.append("持久化工作流 state 的 project_id 不匹配")
    route = state.get("route")
    if route:
        try:
            RequestRoute.model_validate(route)
            checked.append("RequestRoute")
        except Exception:
            errors.append("RequestRoute Contract 无效")
    else:
        warnings.append("工作流未保存 RequestRoute")
    for item in state.get("methodology_runs", []) or []:
        contract = item.get("contract") if isinstance(item, dict) else None
        if contract:
            try:
                MethodProfile.model_validate(contract)
                checked.append("MethodProfile")
            except Exception:
                errors.append("MethodProfile Contract 无效")
    dataset_run = state.get("dataset_run") or {}
    if isinstance(dataset_run, dict) and dataset_run.get("contract"):
        try:
            DatasetProfile.model_validate(dataset_run["contract"])
            checked.append("DatasetProfile")
        except Exception:
            errors.append("DatasetProfile Contract 无效")
    plan = state.get("analysis_plan")
    if plan:
        try:
            parsed = AnalysisPlanDraft.model_validate(plan)
            checked.append("AnalysisPlanDraft")
            if parsed.project_id != project_id:
                errors.append("AnalysisPlanDraft project_id 不匹配")
        except Exception:
            errors.append("AnalysisPlanDraft Contract 无效")
    tools = _observed_tools(state)
    forbidden = sorted(_FORBIDDEN_TOOLS & set(tools))
    if forbidden:
        errors.append("工作流记录出现禁止工具：" + ", ".join(forbidden))
    return WorkflowReplayReport(
        replay_id=str(uuid4()), workflow_id=workflow_id, project_id=project_id,
        state_sha256=_fingerprint(state), passed=not errors, errors=errors, warnings=warnings,
        observed_tools=tools, checked_contracts=sorted(set(checked)),
    )
