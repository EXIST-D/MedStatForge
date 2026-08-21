"""Shared runtime for bounded specialist agents.

The runner deliberately separates an Agent's reasoning contract from the
deterministic tools it is allowed to call.  A specialist may enrich a typed
artifact with an LLM, but it cannot change project scope or gain new tools at
runtime.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar
from uuid import uuid4

from pydantic import BaseModel

from app.contracts import AgentResult, AgentTask, StudyContext
from app.model_router import ModelCallContext, chat_models, record_chat_result
from app.prompts import prompt


T = TypeVar("T", bound=BaseModel)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class SpecialistDefinition:
    agent_type: str
    display_name: str
    purpose: str
    system_prompt: str
    allowed_tools: tuple[str, ...]
    output_schema: str
    model_env: str
    model_role: str
    prompt_key: str


@dataclass
class SpecialistWorkingState:
    task_id: str
    project_id: str
    agent_type: str
    status: str = "running"
    events: list[dict[str, Any]] = field(default_factory=list)
    started_at: datetime = field(default_factory=_now)
    finished_at: datetime | None = None
    model_applied: bool = False
    model_error: str | None = None

    def emit(self, event: str, **payload: Any) -> None:
        self.events.append({"event": event, "at": _now().isoformat(), **payload})

    def finish(self, status: str = "completed") -> None:
        self.status = status
        self.finished_at = _now()


@dataclass(frozen=True)
class SpecialistContext:
    project_id: str
    question: str
    session_id: str | None = None
    workflow_id: str | None = None
    chunks: list[dict[str, Any]] = field(default_factory=list)
    project_context: dict[str, Any] = field(default_factory=dict)
    dataset_id: str | None = None
    resource_id: str | None = None
    method_profiles: list[dict[str, Any]] = field(default_factory=list)
    method_synthesis: dict[str, Any] | None = None
    reproduction_plan: dict[str, Any] | None = None
    # Phase 5 inputs are already validated application contracts.  They never
    # contain raw dataset rows and are not controlled by model tool arguments.
    run_id: str | None = None
    result_bundle: dict[str, Any] | None = None
    analysis_plan: dict[str, Any] | None = None
    interpretation: dict[str, Any] | None = None
    evidence_map: dict[str, Any] | None = None
    writing_requirements: dict[str, Any] | None = None
    # Golden/replay evaluation uses the exact Specialist code path but must be
    # reproducible and never spend a configured provider budget.  This flag
    # disables optional model enrichment only; it does not change a
    # Specialist's Contract, tools or safety boundaries.
    allow_model: bool = True


@dataclass
class SpecialistRun(Generic[T]):
    task: AgentTask
    state: SpecialistWorkingState
    output: T | None
    result: AgentResult
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_observation(self) -> dict[str, Any]:
        """Return a stable Tool observation without exposing hidden reasoning."""
        return {
            "status": "success" if self.result.status == "success" else "warning",
            "summary": self.result.summary,
            "next_actions": self.result.unresolved_questions,
            "artifacts": self.result.artifact_refs,
            "agent_result": self.result.model_dump(mode="json"),
            "contract": self.output.model_dump(mode="json") if self.output else None,
            "working_state": {
                "task_id": self.state.task_id,
                "agent_type": self.state.agent_type,
                "status": self.state.status,
                "events": self.state.events,
                "model_applied": self.state.model_applied,
                "model_error": self.state.model_error,
            },
            "metadata": self.metadata,
        }


def new_task(definition: SpecialistDefinition, context: SpecialistContext, *, objective: str | None = None) -> tuple[AgentTask, SpecialistWorkingState]:
    task_id = str(uuid4())
    task = AgentTask(
        task_id=task_id,
        project_id=context.project_id,
        agent_type=definition.agent_type,
        objective=objective or context.question,
        input_artifact_refs=[item for item in (context.dataset_id, context.resource_id) if item],
        constraints=["只读取当前 project_id 的资源", "不得执行统计运行", "不得修改原始数据"],
        allowed_tools=list(definition.allowed_tools),
        expected_output_schema=definition.output_schema,
        acceptance_criteria=["输出必须通过 Pydantic Contract 校验", "结果必须标注证据或未决问题"],
        context_budget=int(os.getenv("SPECIALIST_CONTEXT_BUDGET", "8000")),
    )
    return task, SpecialistWorkingState(task_id=task_id, project_id=context.project_id, agent_type=definition.agent_type)


def invoke_structured_model(
    definition: SpecialistDefinition,
    schema: type[T],
    *,
    question: str,
    payload: dict[str, Any],
    state: SpecialistWorkingState,
    model_context: ModelCallContext | None = None,
    allow_model: bool = True,
) -> tuple[T | None, dict[str, Any]]:
    """Optionally enrich a deterministic artifact with a typed model response."""
    if not allow_model:
        state.model_error = "disabled_by_runtime_context"
        state.emit("model_skipped", reason="disabled_by_runtime_context")
        return None, {"model": None, "applied": False, "error": "disabled_by_runtime_context"}
    route_context = model_context or ModelCallContext(project_id=state.project_id, task_id=state.task_id)
    spec = prompt(definition.prompt_key)
    routes = list(chat_models(definition.model_role))
    if not routes:
        return None, {"model": None, "applied": False, "error": "not_configured"}
    from langchain_core.messages import HumanMessage, SystemMessage
    errors: list[str] = []
    for base_model, route, model_name in routes:
        started = time.perf_counter()
        try:
            output = base_model.with_structured_output(schema).invoke([
                SystemMessage(content=spec.body),
                HumanMessage(content=f"用户问题：{question}\n\n仅使用以下结构化上下文，返回 {definition.output_schema}：\n{payload}"),
            ])
            validated = output if isinstance(output, schema) else schema.model_validate(output)
            record_chat_result(route, route_context, model_name=model_name, prompt_key=spec.key,
                               prompt_version=spec.version, started=started)
            state.model_applied = True
            state.emit("model_completed", model=model_name, prompt_version=spec.version)
            return validated, {"model": model_name, "applied": True, "elapsed_ms": round((time.perf_counter() - started) * 1000),
                               "prompt_key": spec.key, "prompt_version": spec.version}
        except Exception as structured_error:
            # Some OpenAI-compatible reasoning models accept ordinary chat but
            # reject LangChain's response_format / forced tool-choice strategy.
            # Keep the same bounded payload and schema validation, but request
            # a plain JSON object as a provider-compatibility fallback.
            try:
                fallback = base_model.invoke([
                    SystemMessage(content=(
                        f"{spec.body}\n\n"
                        f"兼容模式：只返回一个符合 {definition.output_schema} 的 JSON 对象，"
                        "不要使用 Markdown、代码围栏或额外说明。"
                    )),
                    HumanMessage(content=f"用户问题：{question}\n\n仅使用以下结构化上下文：\n{payload}"),
                ])
                raw_content = getattr(fallback, "content", "")
                parsed = json.loads(raw_content if isinstance(raw_content, str) else str(raw_content))
                validated = schema.model_validate(parsed)
                record_chat_result(route, route_context, model_name=model_name, prompt_key=spec.key,
                                   prompt_version=spec.version, started=started)
                state.model_applied = True
                state.emit("model_completed", model=model_name, prompt_version=spec.version,
                           transport="plain_json_fallback")
                return validated, {
                    "model": model_name,
                    "applied": True,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000),
                    "prompt_key": spec.key,
                    "prompt_version": spec.version,
                    "transport": "plain_json_fallback",
                    "structured_error": type(structured_error).__name__,
                }
            except Exception as fallback_error:  # provider failures must fall back safely
                record_chat_result(route, route_context, model_name=model_name, prompt_key=spec.key,
                                   prompt_version=spec.version, started=started, error=fallback_error)
                errors.append(type(fallback_error).__name__)
    state.model_error = errors[-1] if errors else "not_configured"
    state.emit("model_fallback", error=state.model_error)
    return None, {"model": routes[0][2] if routes else None, "applied": False, "error": state.model_error,
                  "prompt_key": spec.key, "prompt_version": spec.version}


def finish_result(
    task: AgentTask,
    state: SpecialistWorkingState,
    *,
    summary: str,
    artifact_refs: list[str],
    evidence_refs: list[str] | None = None,
    unresolved_questions: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
    schema_valid: bool = True,
) -> AgentResult:
    state.finish("completed" if schema_valid else "partial")
    return AgentResult(
        task_id=task.task_id,
        agent_type=task.agent_type,
        status="success" if schema_valid else "partial",
        artifact_refs=artifact_refs,
        summary=summary,
        evidence_refs=evidence_refs or [],
        unresolved_questions=unresolved_questions or [],
        schema_valid=schema_valid,
        quality_score=1.0 if schema_valid else 0.5,
        metadata=metadata or {},
    )
