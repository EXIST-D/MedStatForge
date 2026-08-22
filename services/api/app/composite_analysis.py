"""Safe composition of reviewed analysis plans over a reviewed DataBundle.

This is intentionally an orchestration layer: it validates references and
dependencies but never loads data rows or performs an implicit join.  The
private Worker repeats the bundle audit before it dispatches child plans.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping

from app.analysis_module_catalog import module_input_contract
from app.contracts import CompositeAnalysisPlan, CompositePlanItem


class CompositePlanError(ValueError):
    """Raised for a reviewable composite-plan problem, never silently fixed."""


def canonical_composite_sha256(
    *, data_bundle_id: str, research_question: str, items: Iterable[CompositePlanItem], child_plan_hashes: Mapping[str, str],
) -> str:
    payload = {
        "data_bundle_id": data_bundle_id,
        "research_question": research_question.strip(),
        "items": [item.model_dump(mode="json") for item in items],
        "child_plan_hashes": {key: child_plan_hashes[key] for key in sorted(child_plan_hashes)},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def topological_items(items: list[CompositePlanItem]) -> list[CompositePlanItem]:
    """Return stable dependency order and reject missing/cyclic references."""
    by_id = {item.item_id: item for item in items}
    if len(by_id) != len(items) or any(not item_id for item_id in by_id):
        raise CompositePlanError("组合方案子项标识必须唯一且非空")
    for item in items:
        if item.item_id in item.depends_on_item_ids:
            raise CompositePlanError("组合方案子项不能依赖自身")
        missing = sorted(set(item.depends_on_item_ids) - set(by_id))
        if missing:
            raise CompositePlanError(f"子项 {item.label or item.item_id} 依赖了不存在的子项：{', '.join(missing)}")
    ordered: list[CompositePlanItem] = []
    complete: set[str] = set()
    pending = list(sorted(items, key=lambda item: (item.ordinal, item.item_id)))
    while pending:
        ready = [item for item in pending if set(item.depends_on_item_ids).issubset(complete)]
        if not ready:
            raise CompositePlanError("组合方案存在循环依赖，无法确定安全执行顺序")
        for item in ready:
            ordered.append(item)
            complete.add(item.item_id)
            pending.remove(item)
    return ordered


def validate_composite_plan(
    *,
    data_bundle_id: str,
    bundle_status: str,
    bundle_roles: set[str],
    items: list[CompositePlanItem],
    child_plan_modules: Mapping[str, set[str]],
    child_plan_hashes: Mapping[str, str],
    require_confirmed_children: bool = False,
    child_plan_statuses: Mapping[str, str] | None = None,
) -> tuple[list[CompositePlanItem], list[str]]:
    """Validate input modes against module-declared capabilities.

    The function accepts module IDs inferred from each child plan's structured
    steps.  A missing or unregistered module blocks composition rather than
    falling back to a generic assumption.
    """
    if bundle_status not in {"reviewed", "locked"}:
        raise CompositePlanError("数据包必须完成连接审计和人工审阅后才可创建组合方案")
    if not items:
        raise CompositePlanError("组合方案至少需要一个子方案")
    ordered = topological_items(items)
    errors: list[str] = []
    statuses = child_plan_statuses or {}
    for item in ordered:
        if item.analysis_plan_id not in child_plan_modules or item.analysis_plan_id not in child_plan_hashes:
            errors.append(f"子项 {item.label or item.item_id} 引用了不存在或非本项目的分析方案")
            continue
        if require_confirmed_children and statuses.get(item.analysis_plan_id) != "confirmed":
            errors.append(f"子项 {item.label or item.item_id} 的分析方案尚未完成正式确认")
        missing_roles = sorted(set(item.required_roles) - bundle_roles)
        if missing_roles:
            errors.append(f"子项 {item.label or item.item_id} 缺少数据包角色：{', '.join(missing_roles)}")
        module_ids = child_plan_modules[item.analysis_plan_id]
        if not module_ids:
            errors.append(f"子项 {item.label or item.item_id} 没有可识别的统计模块")
        for module_id in sorted(module_ids):
            try:
                capability = module_input_contract(module_id)
            except Exception:
                errors.append(f"子项 {item.label or item.item_id} 的模块 {module_id} 未声明数据包输入能力")
                continue
            if item.input_mode not in capability.supported_input_modes:
                errors.append(f"模块 {module_id} 不支持 {item.input_mode} 输入模式")
            if capability.requires_join_audit and item.input_mode in {"linked_bundle", "longitudinal_bundle"} and bundle_status not in {"reviewed", "locked"}:
                errors.append(f"模块 {module_id} 需要已审阅的跨文件连接审计")
    if errors:
        raise CompositePlanError("；".join(dict.fromkeys(errors)))
    return ordered, []


def composite_contract(
    *, composite_plan_id: str, project_id: str, data_bundle_id: str, research_question: str,
    status: str, items: list[CompositePlanItem], content_sha256: str, confirmation: dict[str, object],
) -> CompositeAnalysisPlan:
    return CompositeAnalysisPlan(
        composite_plan_id=composite_plan_id, project_id=project_id, data_bundle_id=data_bundle_id,
        research_question=research_question, status=status, items=items,
        content_sha256=content_sha256, confirmation=confirmation,
    )
