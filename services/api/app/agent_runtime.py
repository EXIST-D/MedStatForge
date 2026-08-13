"""Durable, tool-using research Agent with a deterministic safety fallback.

The Agent can inspect private project evidence and create drafts, but cannot
confirm or execute statistics.  Those actions remain outside its tool set.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.rag_orchestrator import run_rag


MAX_TOOL_CALLS = int(os.getenv("AGENT_MAX_TOOL_CALLS", "3"))
HISTORY_LIMIT = int(os.getenv("AGENT_HISTORY_MESSAGES", "16"))
SPECIALIST_TOOLS = [
    {"name": "search_knowledge_base", "agent": "文献方法 Agent", "description": "检索当前项目私有文献、代码、量表或规范，并返回带章节引用的证据。"},
    {"name": "inspect_dataset", "agent": "数据探索 Agent", "description": "读取已保存数据集的聚合变量和缺失盘点；绝不返回患者级行。"},
    {"name": "summarize_statistical_methods", "agent": "文献方法 Agent", "description": "从指定资源的块级证据生成统计方法摘要。"},
    {"name": "create_analysis_plan_draft", "agent": "统计方案 Agent", "description": "根据研究问题、数据盘点和文献证据创建可编辑草案；不能确认或执行。"},
    {"name": "explain_analysis_results", "agent": "结果解释 Agent", "description": "解释已导入的统一结果对象和审计产物，不生成未实际运行的结论。"},
]

SYSTEM_PROMPT = """You are MedStatForge, a private medical-statistics research assistant.
Use tools only for the current private project. Prefer evidence before advice.
You may search knowledge, inspect aggregate dataset metadata, summarize methods,
create an editable analysis-plan draft, or explain imported results.
Never confirm a plan, run analysis, access raw patient rows, write arbitrary files,
or claim a statistical result that was not imported from a completed run.
At most {budget} tool calls are allowed in one turn. Cite retrieved evidence by
resource and section in your final answer. If evidence is insufficient, ask a
focused clarification question rather than inventing facts."""


@dataclass
class AgentReply:
    message: str
    tool_calls: list[str]
    trace: dict[str, Any] | None = None
    sources: list[dict[str, Any]] | None = None
    pending_hitl: dict[str, Any] | None = None
    plan_draft: dict[str, Any] | None = None


class ResearchAgentState(TypedDict):
    """Explicit state contract for the durable top-level conversation graph."""

    project_id: str
    message: str
    history: list[dict[str, str]]
    note: str
    chunks: list[dict[str, Any]]
    project_context: NotRequired[dict[str, Any]]
    draft_creator: NotRequired[Any]
    pending_hitl: NotRequired[dict[str, Any] | None]
    events: list[dict[str, Any]]
    reply: NotRequired[AgentReply]


def session_title(message: str) -> str:
    """Safe title fallback; model title generation is optional, never required."""
    compact = re.sub(r"\s+", " ", message).strip()
    return (compact[:38] + "…") if len(compact) > 39 else (compact or "新的研究对话")


def update_persistent_note(previous: str | None, message: str) -> str:
    """Keep a bounded local research-memory note without persisting raw data rows."""
    text = re.sub(r"\s+", " ", message).strip()
    if not text:
        return previous
    segments = [item.strip() for item in (previous or "").split("\n") if item.strip()]
    if text not in segments:
        segments.append(text[:400])
    return "\n".join(segments[-6:])[:2000]


def _events(kind: str, **payload: Any) -> dict[str, Any]:
    return {"type": kind, **payload}


def _safe_execution_request(message: str) -> bool:
    lowered = message.lower()
    return any(value in lowered for value in ("直接执行", "执行", "运行", "run analysis", "execute analysis"))


def _needs_knowledge(message: str) -> bool:
    lowered = message.lower()
    return any(value in lowered for value in ("文献", "参考", "方法", "统计", "回归", "logistic", "cox", "检索", "复现"))


def _tool_search(project_id: str, message: str, chunks: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    result = run_rag(project_id, message, chunks)
    trace = result["trace"]
    docs = result["results"]
    return trace, docs


def _offline_reply(
    project_id: str,
    message: str,
    chunks: list[dict[str, Any]],
    *,
    pending_hitl: dict[str, Any] | None = None,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
) -> AgentReply:
    if _safe_execution_request(message):
        return AgentReply(
            message="统计执行必须先经过数据盘点、方案编辑与研究者明确确认。我可以先检索方法证据并创建可审阅草案。",
            tool_calls=[],
        )
    if pending_hitl:
        message = f"{pending_hitl.get('original_question', '')}\n用户补充：{message}"
    if "创建" in message and "方案" in message and draft_creator:
        draft = draft_creator(message, None)
        return AgentReply(
            message="已创建一份可编辑的统计方案草案。请在方案页补充研究人群、结局、暴露、协变量与缺失值策略；确认与执行仍必须由研究者完成。",
            tool_calls=["create_analysis_plan_draft"],
            plan_draft=draft,
        )
    if _needs_knowledge(message) or pending_hitl:
        trace, docs = _tool_search(project_id, message, chunks)
        if trace.get("retrieval_status") in {"clarify", "scope_select"}:
            hitl = {
                "original_question": message,
                "route": trace.get("retrieval_status"),
                "prompt": trace.get("hitl_prompt") or "请补充研究范围。",
                "options": trace.get("hitl_options") or [],
            }
            return AgentReply(message=str(hitl["prompt"]), tool_calls=["search_knowledge_base"], trace=trace, pending_hitl=hitl)
        citations = [f"{doc.get('filename', '资源')} · {doc.get('section', '未分类章节')}" for doc in docs[:3]]
        suffix = f"证据来源：{'；'.join(citations)}。" if citations else "当前私有知识库未找到足够的直接证据。"
        return AgentReply(message=f"我已完成私有知识库检索。{suffix} 如需落地分析，我可以创建可编辑统计方案草案。", tool_calls=["search_knowledge_base"], trace=trace, sources=docs[:4])
    return AgentReply(message="请描述研究问题、结局、暴露与可用数据；我会按需检索文献方法、盘点数据，并生成可审阅方案。", tool_calls=[])


def _model_available() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip() and os.getenv("AGENT_MODEL", "").strip())


def build_research_graph():
    """Compile the uniform top-level Agent graph used for every conversation.

    The LangGraph wrapper makes stages inspectable and gives the product one
    orchestrator boundary, while ``agent_turn`` internally runs LangChain's
    ``create_agent`` loop whenever a model is configured.
    """
    from langgraph.graph import END, START, StateGraph

    def prepare_context(state: dict[str, Any]) -> dict[str, Any]:
        return {"events": [*_as_events(state), _events("agent_step", label="正在解析研究需求", stage="intent")]}

    def agent_turn(state: dict[str, Any]) -> dict[str, Any]:
        reply = respond(
            str(state["project_id"]), str(state["message"]), list(state.get("history", [])),
            str(state.get("note", "")), list(state.get("chunks", [])), pending_hitl=state.get("pending_hitl"),
            project_context=state.get("project_context"), draft_creator=state.get("draft_creator"),
        )
        return {"reply": reply, "events": _reply_events(reply)}

    def finalize(state: dict[str, Any]) -> dict[str, Any]:
        return {"events": [*_as_events(state), _events("done")]}

    graph = StateGraph(ResearchAgentState)
    graph.add_node("prepare_context", prepare_context)
    graph.add_node("agent_turn", agent_turn)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "prepare_context")
    graph.add_edge("prepare_context", "agent_turn")
    graph.add_edge("agent_turn", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def _as_events(state: dict[str, Any]) -> list[dict[str, Any]]:
    return list(state.get("events", []))


def _reply_events(reply: AgentReply) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for tool_name in reply.tool_calls:
        events.append(_events("tool_call", name=tool_name, status="completed"))
    if reply.trace:
        events.extend([_events("agent_step", label="已完成分层混合检索与证据评估", stage="rag"), _events("trace", rag_trace=reply.trace)])
    if reply.sources:
        events.append(_events("sources", sources=reply.sources))
    if reply.pending_hitl:
        events.append(_events("hitl_request", hitl=reply.pending_hitl))
    # A stable token event lets the UI progressively paint both deterministic
    # fallback prose and provider-produced prose. The final ``content`` event
    # remains the durable message payload used by API consumers and storage.
    for fragment in re.findall(r"\S+\s*", reply.message):
        events.append(_events("token", content=fragment))
    events.append(_events("content", content=reply.message))
    return events


def _tool_observation(summary: str, *, status: str = "success", next_actions: list[str] | None = None, artifacts: list[str] | None = None, **extra: Any) -> str:
    """Stable, compact tool response schema for model observations."""
    return json.dumps({
        "status": status,
        "summary": summary,
        "next_actions": next_actions or [],
        "artifacts": artifacts or [],
        **extra,
    }, ensure_ascii=False)


def _model_agent_reply(
    project_id: str,
    message: str,
    history: list[dict[str, str]],
    note: str,
    chunks: list[dict[str, Any]],
    *,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
) -> AgentReply:
    """Use LangChain create_agent when enabled; fall back on any model/tool error.

    Dynamic request-scoped tools keep project identity outside LLM-controlled
    arguments.  The tool list intentionally excludes confirm/execute.
    """
    from langchain.agents import create_agent
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI

    calls: list[str] = []
    traces: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    drafts: list[dict[str, Any]] = []
    context_data = project_context or {}

    def allow(name: str) -> bool:
        if len(calls) >= MAX_TOOL_CALLS:
            return False
        calls.append(name)
        return True

    @tool("search_knowledge_base")
    def search_knowledge_base(query: str) -> str:
        """Search the current project's private knowledge base for cited evidence."""
        if not allow("search_knowledge_base"):
            return _tool_observation("本轮工具调用预算已用尽，请基于已有证据给出结论。", status="warning")
        trace, docs = _tool_search(project_id, query, chunks)
        traces.append(trace)
        sources.extend(docs[:8])
        return _tool_observation("已完成项目私有知识库检索。", next_actions=["必要时询问研究范围", "基于章节引用形成建议"], documents=docs[:8], trace=trace)

    @tool("inspect_dataset")
    def inspect_dataset(dataset_id: str = "") -> str:
        """Inspect aggregate metadata for datasets attached to this project; never return raw rows."""
        if not allow("inspect_dataset"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        datasets = list(context_data.get("datasets", []))
        selected = [item for item in datasets if not dataset_id or item.get("id") == dataset_id]
        if not selected:
            return _tool_observation("当前项目没有可盘点的数据集，或指定数据集不属于当前项目。", status="warning", next_actions=["上传 CSV", "选择当前项目的数据集"])
        return _tool_observation("已读取仅含聚合信息的数据盘点。", next_actions=["明确主要结局与暴露", "生成统计方案草案"], datasets=selected)

    @tool("summarize_statistical_methods")
    def summarize_statistical_methods(resource_id: str = "") -> str:
        """Return a saved MethodProfile for one current-project resource, never external knowledge."""
        if not allow("summarize_statistical_methods"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        profiles = list(context_data.get("method_profiles", []))
        selected = [item for item in profiles if not resource_id or item.get("resource_id") == resource_id]
        if not selected:
            return _tool_observation("未找到已生成的 MethodProfile。", status="warning", next_actions=["先在知识库为目标资源生成方法摘要", "改用 search_knowledge_base 检索章节证据"])
        return _tool_observation("已返回当前项目资源的结构化统计方法摘要。", next_actions=["核对研究设计是否可复现", "创建可编辑方案草案"], method_profiles=selected)

    @tool("create_analysis_plan_draft")
    def create_analysis_plan_draft(research_question: str, dataset_id: str = "") -> str:
        """Create a review-only analysis-plan draft. It cannot confirm or execute a plan."""
        if not allow("create_analysis_plan_draft"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        if draft_creator is None:
            return _tool_observation("当前请求无法创建草案。", status="error", next_actions=["从方案页创建草案"])
        draft = draft_creator(research_question, dataset_id or None)
        drafts.append(draft)
        return _tool_observation("已创建等待研究者审阅的统计方案草案。", next_actions=["打开表单化方案审阅", "补齐变量角色与缺失值策略"], artifacts=[str(draft["id"])], plan=draft)

    @tool("explain_analysis_results")
    def explain_analysis_results(run_id: str = "") -> str:
        """Explain only imported, completed run objects and their audit artifacts."""
        if not allow("explain_analysis_results"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        runs = list(context_data.get("runs", []))
        selected = [item for item in runs if not run_id or item.get("id") == run_id]
        completed = [item for item in selected if item.get("status") == "completed"]
        if not completed:
            return _tool_observation("没有可解释的已完成运行结果。", status="warning", next_actions=["先在方案页确认并提交运行", "选择已完成的运行记录"])
        return _tool_observation("已读取已导入的结果对象与审计产物；不可据此虚构未运行分析。", next_actions=["核对模型假设和审计产物", "在结果页复核"], runs=completed)

    model = ChatOpenAI(model=os.environ["AGENT_MODEL"], api_key=os.environ["OPENAI_API_KEY"], base_url=os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com"), temperature=0)
    agent = create_agent(
        model=model,
        tools=[search_knowledge_base, inspect_dataset, summarize_statistical_methods, create_analysis_plan_draft, explain_analysis_results],
        system_prompt=SYSTEM_PROMPT.format(budget=MAX_TOOL_CALLS),
    )
    context = "\n".join(f"{item['role']}: {item['content']}" for item in history[-HISTORY_LIMIT:])
    response = agent.invoke({"messages": [SystemMessage(content=f"Persistent research note:\n{note}\n\nRecent history:\n{context}"), HumanMessage(content=message)]}, config={"recursion_limit": MAX_TOOL_CALLS * 2 + 2})
    last = response["messages"][-1]
    return AgentReply(message=str(last.content), tool_calls=calls, trace=traces[-1] if traces else None, sources=sources[:4] or None, plan_draft=drafts[-1] if drafts else None)


def respond(
    project_id: str,
    message: str,
    history: list[dict[str, str]],
    note: str,
    chunks: list[dict[str, Any]],
    *,
    pending_hitl: dict[str, Any] | None = None,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
) -> AgentReply:
    if _safe_execution_request(message):
        return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl, project_context=project_context, draft_creator=draft_creator)
    if _model_available() and not pending_hitl:
        try:
            return _model_agent_reply(project_id, message, history, note, chunks, project_context=project_context, draft_creator=draft_creator)
        except Exception:
            # Do not expose provider internals or keys. Trace remains truthful
            # through the deterministic tool path.
            return _offline_reply(project_id, message, chunks, project_context=project_context, draft_creator=draft_creator)
    return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl, project_context=project_context, draft_creator=draft_creator)


def stream_reply(
    project_id: str,
    message: str,
    history: list[dict[str, str]],
    note: str,
    chunks: list[dict[str, Any]],
    *,
    pending_hitl: dict[str, Any] | None = None,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
) -> Iterator[dict[str, Any]]:
    graph = build_research_graph()
    initial: ResearchAgentState = {
        "project_id": project_id, "message": message, "history": history, "note": note, "chunks": chunks,
        "pending_hitl": pending_hitl, "project_context": project_context or {}, "draft_creator": draft_creator, "events": [],
    }
    # ``updates`` makes parse/tool/trace events reach the SSE response as each
    # graph node completes rather than buffering until the whole graph ends.
    for update in graph.stream(initial, stream_mode="updates"):
        for node, payload in update.items():
            if node == "prepare_context":
                yield _events("agent_step", label="正在解析研究需求", stage="intent")
            elif node == "agent_turn":
                reply = payload.get("reply")
                if isinstance(reply, AgentReply):
                    yield from _reply_events(reply)
            elif node == "finalize":
                yield _events("done")
