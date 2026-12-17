"""Durable parent LangGraph for bounded medical-research workflows.

Checkpoints intentionally contain identifiers, contracts and HITL decisions only.
Project chunks and aggregate context are runtime observations which are loaded by
the API for each invocation; neither raw rows nor document excerpts are placed in
the LangGraph checkpointer.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable, TypedDict

from app.contracts import AnalysisPlanDraft, DatasetProfile, MethodProfile, MethodSynthesis, ReproductionPlan, RequestRoute
from app.method_reproduction import build_reproduction_plan
from app.plan_validation import approval_payload, validate_plan
from app.rag_orchestrator import run_rag
from app.request_router import route_request
from app.specialist_agents import SpecialistContext, run_specialist
from app.specialist_agents.methodology import run_many as run_methodology_many, synthesize as synthesize_methodology_profiles


class ResearchWorkflowState(TypedDict, total=False):
    """Reference-only state persisted by LangGraph."""
    project_id: str
    question: str
    dataset_id: str | None
    resource_ids: list[str]
    route: dict[str, Any]
    methodology_runs: list[dict[str, Any]]
    method_synthesis: dict[str, Any]
    method_synthesis_run: dict[str, Any]
    reproduction_plan: dict[str, Any]
    dataset_run: dict[str, Any]
    rag: dict[str, Any]
    analysis_plan: dict[str, Any]
    planning_run: dict[str, Any]
    validation: dict[str, Any]
    approval: dict[str, Any]
    status: str
    response: str
    hitl_decision: dict[str, Any]


@dataclass(frozen=True)
class WorkflowRuntimeContext:
    """Ephemeral project observations; never saved in checkpoints."""
    chunks: list[dict[str, Any]]
    project_context: dict[str, Any]


_memory_checkpointer = None
_postgres_checkpointer = None
_postgres_context_manager = None
_checkpointer_lock = Lock()


def _checkpoint_database_url() -> str:
    database_url = os.getenv("DATABASE_URL", "sqlite:////tmp/medstatforge.db")
    return database_url.replace("postgresql+psycopg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")


def get_workflow_checkpointer():
    """Return PostgreSQL saver in production, MemorySaver only for SQLite tests."""
    global _memory_checkpointer, _postgres_checkpointer, _postgres_context_manager
    database_url = os.getenv("DATABASE_URL", "sqlite:////tmp/medstatforge.db")
    with _checkpointer_lock:
        if database_url.startswith("sqlite"):
            if _memory_checkpointer is None:
                from langgraph.checkpoint.memory import MemorySaver
                _memory_checkpointer = MemorySaver()
            return _memory_checkpointer
        if _postgres_checkpointer is None:
            try:
                from langgraph.checkpoint.postgres import PostgresSaver
            except ImportError as exc:  # pragma: no cover - deployment guard
                raise RuntimeError("PostgreSQL 部署必须安装 langgraph-checkpoint-postgres 才能恢复 HITL 工作流") from exc
            _postgres_context_manager = PostgresSaver.from_conn_string(_checkpoint_database_url())
            _postgres_checkpointer = _postgres_context_manager.__enter__()
            _postgres_checkpointer.setup()
        return _postgres_checkpointer


def initialize_workflow_checkpointing() -> None:
    """Create LangGraph-owned checkpoint tables; Alembic owns application tables."""
    get_workflow_checkpointer()


def _thread_config(workflow_id: str) -> dict[str, dict[str, str]]:
    return {"configurable": {"thread_id": f"research-workflow:{workflow_id}"}}


def _without_interrupt_metadata(state: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in state.items() if key != "__interrupt__"}


def _durable_specialist_observation(run) -> dict[str, Any]:
    """Serialize a specialist result without its transient evidence bundle.

    A MethodProfile carries only chunk identifiers as evidence references.  The
    detailed RAG excerpts held in ``SpecialistRun.metadata`` are useful while a
    request is executing but must never become a LangGraph checkpoint, workflow
    row, or artifact-version payload.
    """
    output = run.output.model_dump(mode="json") if run.output else None
    safe_events = [
        {key: event[key] for key in ("event", "at", "recall_count", "trace_status", "model", "prompt_version", "error") if key in event}
        for event in run.state.events
    ]
    return {
        "status": "success" if run.result.status == "success" else "warning",
        "summary": run.result.summary,
        "next_actions": run.result.unresolved_questions,
        "artifacts": run.result.artifact_refs,
        "agent_result": {
            "task_id": run.result.task_id,
            "agent_type": run.result.agent_type,
            "status": run.result.status,
            "artifact_refs": run.result.artifact_refs,
            "evidence_refs": run.result.evidence_refs,
            "unresolved_questions": run.result.unresolved_questions,
            "schema_valid": run.result.schema_valid,
            "quality_score": run.result.quality_score,
        },
        "contract": output,
        "working_state": {
            "task_id": run.state.task_id,
            "agent_type": run.state.agent_type,
            "status": run.state.status,
            "events": safe_events,
            "model_applied": run.state.model_applied,
            "model_error": run.state.model_error,
        },
        "metadata": {
            key: run.metadata[key]
            for key in ("model", "applied", "elapsed_ms", "error", "prompt_key", "prompt_version", "reducer")
            if key in run.metadata
        },
    }


def _durable_rag_observation(result: dict[str, Any]) -> dict[str, Any]:
    """Keep retrieval audit identifiers/metrics, never retrieved text."""
    trace = result.get("trace") or {}
    safe_trace = {
        key: trace[key]
        for key in (
            "trace_id", "retrieval_status", "retrieval_mode", "candidate_count", "rerank_status",
            "evidence_confidence", "merge_count", "elapsed_ms", "rewritten", "subquestion_count",
        )
        if key in trace
    }
    return {
        "trace": safe_trace,
        "result_chunk_ids": [str(item.get("id")) for item in result.get("results", []) if item.get("id")],
    }


def build_research_workflow_graph(
    runtime_context: WorkflowRuntimeContext,
    *,
    checkpointer=None,
    on_step: Callable[[dict[str, Any]], None] | None = None,
):
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def emit(label: str, detail: str = "") -> None:
        if on_step:
            on_step({"type": "workflow_step", "step": {"label": label, "detail": detail}})

    def load_context(_: ResearchWorkflowState) -> dict[str, Any]:
        emit("正在加载项目研究上下文", "仅载入项目范围的引用和聚合元数据")
        return {"status": "running"}

    def route(state: ResearchWorkflowState) -> dict[str, Any]:
        request_route = route_request(
            state["question"],
            has_dataset=bool(runtime_context.project_context.get("datasets")),
            has_documents=bool(runtime_context.chunks),
        )
        emit("请求已路由", request_route.intent)
        return {"route": request_route.model_dump(mode="json")}

    def choose(state: ResearchWorkflowState) -> str:
        intent = RequestRoute.model_validate(state["route"]).intent
        if intent in {"analysis_planning", "method_reproduction", "full_research_workflow", "data_exploration"} and not state.get("dataset_id"):
            return "direct"
        if intent in {"rag_qa", "method_extraction"} and not state.get("resource_ids"):
            return "direct"
        if intent == "rag_qa": return "rag"
        if intent == "method_extraction": return "methods"
        if intent == "data_exploration": return "data"
        if intent in {"analysis_planning", "method_reproduction", "full_research_workflow"}: return "research"
        return "direct"

    def direct(_: ResearchWorkflowState) -> dict[str, Any]:
        return {"status": "completed", "response": "请选择本次要分析的数据集或要检索的参考文献，再开始研究。"}

    def rag(state: ResearchWorkflowState) -> dict[str, Any]:
        emit("正在执行项目私有知识库检索")
        result = run_rag(state["project_id"], state["question"], runtime_context.chunks, on_step=on_step)
        return {"rag": _durable_rag_observation(result), "status": "completed", "response": "已完成私有知识库证据检索。"}

    def methods(state: ResearchWorkflowState, *, reduce_profiles: bool = True) -> dict[str, Any]:
        resource_ids = state.get("resource_ids") or []
        if not resource_ids:
            return {"methodology_runs": []}
        emit("正在提取文献方法", f"{len(resource_ids)} 个资源")
        context = SpecialistContext(
            project_id=state["project_id"], question=state["question"], chunks=runtime_context.chunks,
            project_context=runtime_context.project_context,
        )
        runs = run_methodology_many(context, resource_ids=[item for item in resource_ids if item], on_step=on_step)
        result: dict[str, Any] = {"methodology_runs": [_durable_specialist_observation(run) for run in runs], "status": "completed", "response": "已完成 MethodProfile 提取。"}
        profiles = [run.output for run in runs if run.output]
        # A method-only request may still cover several papers.  The reducer
        # remains deterministic and contract-only, with no data mapping here.
        if reduce_profiles and len(resource_ids) >= 2 and profiles:
            synthesis_run = synthesize_methodology_profiles(context, resource_ids=[item for item in resource_ids if item], profiles=profiles, on_step=on_step)
            if synthesis_run.output:
                result["method_synthesis"] = synthesis_run.output.model_dump(mode="json")
                result["method_synthesis_run"] = _durable_specialist_observation(synthesis_run)
                result["response"] = "已完成 MethodProfile 提取与多篇论文方法综合。"
        return result

    def data(state: ResearchWorkflowState) -> dict[str, Any]:
        emit("正在执行只读数据盘点")
        run = run_specialist("data_explorer_agent", SpecialistContext(
            project_id=state["project_id"], question=state["question"], project_context=runtime_context.project_context,
            dataset_id=state.get("dataset_id"),
        ), on_step=on_step)
        return {"dataset_run": _durable_specialist_observation(run), "status": "completed", "response": "已完成 DatasetProfile 盘点。"}

    def research_context(state: ResearchWorkflowState) -> dict[str, Any]:
        emit("正在并行汇总文献方法与数据可行性")
        with ThreadPoolExecutor(max_workers=2) as pool:
            method_future = pool.submit(methods, state, reduce_profiles=False)
            data_future = pool.submit(data, state)
            method_result, data_result = method_future.result(), data_future.result()
        result: dict[str, Any] = {**method_result, **data_result}
        profiles = [MethodProfile.model_validate(item["contract"]) for item in method_result.get("methodology_runs", []) if item.get("contract")]
        resource_ids = [item for item in state.get("resource_ids", []) if item]
        if profiles and resource_ids:
            # Map (profiles) and data inspection ran in parallel above; reduce
            # and reproduction mapping are deliberately serialized afterwards.
            context = SpecialistContext(project_id=state["project_id"], question=state["question"], project_context=runtime_context.project_context)
            synthesis = MethodSynthesis.model_validate(method_result["method_synthesis"]) if method_result.get("method_synthesis") else None
            if synthesis is None:
                synthesis_run = synthesize_methodology_profiles(context, resource_ids=resource_ids, profiles=profiles, on_step=on_step)
                if synthesis_run.output:
                    synthesis = synthesis_run.output
                    result["method_synthesis"] = synthesis.model_dump(mode="json")
                    result["method_synthesis_run"] = _durable_specialist_observation(synthesis_run)
            if synthesis is not None:
                dataset_observation = data_result.get("dataset_run") or {}
                if dataset_observation.get("contract"):
                    dataset = DatasetProfile.model_validate(dataset_observation["contract"])
                    reproduction = build_reproduction_plan(
                        project_id=state["project_id"], research_question=state["question"], dataset=dataset,
                        method_synthesis=synthesis, profiles=profiles,
                    )
                    result["reproduction_plan"] = reproduction.model_dump(mode="json")
        return result

    def plan(state: ResearchWorkflowState) -> dict[str, Any]:
        emit("正在生成可审阅统计方案")
        context = dict(runtime_context.project_context)
        profiles = [{"method_profile": item["contract"]} for item in state.get("methodology_runs", []) if item.get("contract")]
        context["method_profiles"] = profiles
        if state.get("method_synthesis"):
            context["method_synthesis"] = state["method_synthesis"]
        if state.get("reproduction_plan"):
            context["reproduction_plan"] = state["reproduction_plan"]
        run = run_specialist("statistical_planning_agent", SpecialistContext(
            project_id=state["project_id"], question=state["question"], project_context=context,
            dataset_id=state.get("dataset_id"), method_profiles=profiles,
            method_synthesis=state.get("method_synthesis"), reproduction_plan=state.get("reproduction_plan"),
        ), on_step=on_step)
        return {"analysis_plan": run.output.model_dump(mode="json"), "planning_run": _durable_specialist_observation(run)}

    def validate(state: ResearchWorkflowState) -> dict[str, Any]:
        emit("正在进行确定性方案校验")
        plan_contract = AnalysisPlanDraft.model_validate(state["analysis_plan"])
        dataset_run = state.get("dataset_run") or {}
        dataset_contract = DatasetProfile.model_validate(dataset_run["contract"]) if dataset_run.get("contract") else None
        validation = validate_plan(plan_contract, dataset_contract)
        approval = approval_payload(plan_contract, validation) if validation.valid else None
        return {"validation": validation.model_dump(mode="json"), "approval": approval.model_dump(mode="json") if approval else {},
                "status": "awaiting_confirmation" if validation.valid else "needs_revision",
                "response": "方案已通过校验，等待研究者确认。" if validation.valid else "方案尚不能确认，请补齐校验指出的字段。"}

    def after_validation(state: ResearchWorkflowState) -> str:
        return "review" if state.get("status") == "awaiting_confirmation" else "finish"

    def human_review(state: ResearchWorkflowState) -> dict[str, Any]:
        """Pause durably; resuming review cannot grant execution permission."""
        approval = state.get("approval") or {}
        decision = interrupt({"kind": "analysis_plan_review", "plan_id": (state.get("analysis_plan") or {}).get("plan_id"),
                              "plan_hash": approval.get("plan_hash"), "approval": approval,
                              "notice": "恢复工作流只接受研究者审阅结果；统计执行仍须调用独立 confirm 端点。"})
        value = decision if isinstance(decision, dict) else {"decision": "revise", "comment": "无效的审阅恢复载荷"}
        choice, comment = str(value.get("decision", "revise")).lower(), str(value.get("comment", ""))[:2000]
        if choice == "approve":
            return {"status": "ready_for_plan_confirmation", "response": "研究者已审阅方案；仍需在统计方案页面显式确认后才可执行。", "hitl_decision": {"decision": choice, "comment": comment}}
        if choice == "cancel":
            return {"status": "cancelled", "response": "研究者取消了该方案流程，未触发统计执行。", "hitl_decision": {"decision": choice, "comment": comment}}
        return {"status": "needs_revision", "response": "研究者要求修改方案；请更新研究问题、数据说明或方法约束后重新发起。", "hitl_decision": {"decision": "revise", "comment": comment}}

    graph = StateGraph(ResearchWorkflowState)
    graph.add_node("load_context", load_context); graph.add_node("route_request", route); graph.add_node("direct_chat", direct)
    graph.add_node("rag_qa", rag); graph.add_node("methodology", methods); graph.add_node("data_explorer", data)
    graph.add_node("parallel_research_context", research_context); graph.add_node("statistical_planning", plan)
    graph.add_node("validate_analysis_plan", validate); graph.add_node("human_plan_review", human_review)
    graph.add_edge(START, "load_context"); graph.add_edge("load_context", "route_request")
    graph.add_conditional_edges("route_request", choose, {"direct": "direct_chat", "rag": "rag_qa", "methods": "methodology", "data": "data_explorer", "research": "parallel_research_context"})
    graph.add_edge("parallel_research_context", "statistical_planning"); graph.add_edge("statistical_planning", "validate_analysis_plan")
    graph.add_conditional_edges("validate_analysis_plan", after_validation, {"review": "human_plan_review", "finish": END})
    for node in ("direct_chat", "rag_qa", "methodology", "data_explorer", "human_plan_review"): graph.add_edge(node, END)
    return graph.compile(checkpointer=checkpointer or get_workflow_checkpointer())


def run_research_workflow(project_id: str, question: str, runtime_context: WorkflowRuntimeContext, *, workflow_id: str, dataset_id: str | None = None, resource_ids: list[str] | None = None, on_step: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    graph = build_research_workflow_graph(runtime_context, on_step=on_step)
    return _without_interrupt_metadata(graph.invoke({"project_id": project_id, "question": question, "dataset_id": dataset_id, "resource_ids": resource_ids or []}, config=_thread_config(workflow_id)))


def resume_research_workflow(runtime_context: WorkflowRuntimeContext, *, workflow_id: str, resume_value: dict[str, Any], on_step: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Resume a durable graph checkpoint using a project-bound workflow id."""
    from langgraph.types import Command
    graph = build_research_workflow_graph(runtime_context, on_step=on_step)
    return _without_interrupt_metadata(graph.invoke(Command(resume=resume_value), config=_thread_config(workflow_id)))
