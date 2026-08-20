"""Read-only Data Explorer Specialist."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.contracts import DatasetProfile
from app.contracts.adapters import dataset_profile_from_legacy
from app.prompts import prompt

from .base import SpecialistContext, SpecialistDefinition, SpecialistRun, finish_result, invoke_structured_model, new_task


DEFINITION = SpecialistDefinition(
    agent_type="data_explorer_agent",
    display_name="Data Explorer Agent",
    purpose="解释项目内数据集的聚合盘点、变量候选角色和数据质量问题。",
    system_prompt=prompt("data_explorer_agent").body,
    allowed_tools=("read_dataset_schema", "calculate_missing_rate", "metadata.read"),
    output_schema="DatasetProfile",
    model_env="FAST_MODEL",
    model_role="data_explorer",
    prompt_key="data_explorer_agent",
)


def run(context: SpecialistContext, *, on_step: Callable[[dict[str, Any]], None] | None = None) -> SpecialistRun[DatasetProfile]:
    task, state = new_task(DEFINITION, context, objective=f"盘点当前项目数据集：{context.dataset_id or '自动选择'}")
    state.emit("started", allowed_tools=list(DEFINITION.allowed_tools))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在盘点数据集", "task_id": task.task_id})
    datasets = list(context.project_context.get("datasets", []))
    selected = [item for item in datasets if not context.dataset_id or item.get("id") == context.dataset_id]
    if not selected:
        output = DatasetProfile(dataset_id=context.dataset_id or "unknown", decisions_required=["当前项目没有可用数据集，请先上传 CSV。"])
        result = finish_result(task, state, summary="当前项目没有可盘点的数据集。", artifact_refs=[], unresolved_questions=output.decisions_required, schema_valid=True)
        return SpecialistRun(task=task, state=state, output=output, result=result, metadata={"model": {"applied": False, "error": "dataset_not_found"}})
    item = selected[0]
    deterministic = item.get("dataset_profile") or dataset_profile_from_legacy(item.get("profile", {}), dataset_id=str(item.get("id")), sha256=str(item.get("sha256") or "")).model_dump(mode="json")
    fallback = DatasetProfile.model_validate(deterministic)
    enriched, model_meta = invoke_structured_model(
        DEFINITION, DatasetProfile, question=context.question,
        payload={"dataset_profile": fallback.model_dump(mode="json")}, state=state,
        allow_model=context.allow_model,
    )
    output = enriched or fallback
    output = output.model_copy(update={"dataset_id": str(item.get("id"))})
    result = finish_result(
        task,
        state,
        summary="已完成只读数据盘点并生成 DatasetProfile。",
        artifact_refs=[output.dataset_id],
        unresolved_questions=output.decisions_required,
        metadata={"model": model_meta},
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata=model_meta)
