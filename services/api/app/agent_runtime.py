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
from typing import Any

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
    pending_hitl: dict[str, Any] | None = None
    plan_draft: dict[str, Any] | None = None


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


def _offline_reply(project_id: str, message: str, chunks: list[dict[str, Any]], *, pending_hitl: dict[str, Any] | None = None) -> AgentReply:
    if _safe_execution_request(message):
        return AgentReply(
            message="统计执行必须先经过数据盘点、方案编辑与研究者明确确认。我可以先检索方法证据并创建可审阅草案。",
            tool_calls=[],
        )
    if pending_hitl:
        message = f"{pending_hitl.get('original_question', '')}\n用户补充：{message}"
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
        return AgentReply(message=f"我已完成私有知识库检索。{suffix} 如需落地分析，我可以创建可编辑统计方案草案。", tool_calls=["search_knowledge_base"], trace=trace)
    return AgentReply(message="请描述研究问题、结局、暴露与可用数据；我会按需检索文献方法、盘点数据，并生成可审阅方案。", tool_calls=[])


def _model_available() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip() and os.getenv("AGENT_MODEL", "").strip())


def _model_agent_reply(project_id: str, message: str, history: list[dict[str, str]], note: str, chunks: list[dict[str, Any]]) -> AgentReply:
    """Use LangChain create_agent when enabled; fall back on any model/tool error.

    Dynamic request-scoped tools keep project identity outside LLM-controlled
    arguments.  The tool list intentionally excludes confirm/execute.
    """
    from langchain.agents import create_agent
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI

    calls: list[str] = []

    @tool("search_knowledge_base")
    def search_knowledge_base(query: str) -> str:
        """Search the current project's private knowledge base for cited evidence."""
        if len(calls) >= MAX_TOOL_CALLS:
            return "Tool budget reached. Provide a final answer from existing evidence."
        calls.append("search_knowledge_base")
        trace, docs = _tool_search(project_id, query, chunks)
        return json.dumps({"trace": trace, "documents": docs[:8]}, ensure_ascii=False)

    @tool("inspect_dataset")
    def inspect_dataset() -> str:
        """Inspect aggregate metadata for datasets attached to this project; never return raw rows."""
        if len(calls) >= MAX_TOOL_CALLS:
            return "Tool budget reached."
        calls.append("inspect_dataset")
        return "Use the project dataset inventory supplied in the system context; raw rows are unavailable to Agent tools."

    @tool("create_analysis_plan_draft")
    def create_analysis_plan_draft(research_question: str) -> str:
        """Create a review-only analysis-plan draft. It cannot confirm or execute a plan."""
        if len(calls) >= MAX_TOOL_CALLS:
            return "Tool budget reached."
        calls.append("create_analysis_plan_draft")
        return json.dumps({"status": "draft_requested", "research_question": research_question, "next_action": "open the form-based plan reviewer"}, ensure_ascii=False)

    model = ChatOpenAI(model=os.environ["AGENT_MODEL"], api_key=os.environ["OPENAI_API_KEY"], base_url=os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com"), temperature=0)
    agent = create_agent(model=model, tools=[search_knowledge_base, inspect_dataset, create_analysis_plan_draft], system_prompt=SYSTEM_PROMPT.format(budget=MAX_TOOL_CALLS))
    context = "\n".join(f"{item['role']}: {item['content']}" for item in history[-HISTORY_LIMIT:])
    response = agent.invoke({"messages": [SystemMessage(content=f"Persistent research note:\n{note}\n\nRecent history:\n{context}"), HumanMessage(content=message)]}, config={"recursion_limit": MAX_TOOL_CALLS * 2 + 2})
    last = response["messages"][-1]
    return AgentReply(message=str(last.content), tool_calls=calls)


def respond(project_id: str, message: str, history: list[dict[str, str]], note: str, chunks: list[dict[str, Any]], *, pending_hitl: dict[str, Any] | None = None) -> AgentReply:
    if _safe_execution_request(message):
        return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl)
    if _model_available() and not pending_hitl:
        try:
            return _model_agent_reply(project_id, message, history, note, chunks)
        except Exception:
            # Do not expose provider internals or keys. Trace remains truthful
            # through the deterministic tool path.
            return _offline_reply(project_id, message, chunks)
    return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl)


def stream_reply(project_id: str, message: str, history: list[dict[str, str]], note: str, chunks: list[dict[str, Any]], *, pending_hitl: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
    yield _events("agent_step", label="正在解析研究需求", stage="intent")
    reply = respond(project_id, message, history, note, chunks, pending_hitl=pending_hitl)
    for tool_name in reply.tool_calls:
        yield _events("tool_call", name=tool_name, status="completed")
    if reply.trace:
        yield _events("agent_step", label="已完成分层混合检索与证据评估", stage="rag")
        yield _events("trace", rag_trace=reply.trace)
    if reply.pending_hitl:
        yield _events("hitl_request", hitl=reply.pending_hitl)
    yield _events("content", content=reply.message)
    yield _events("done")
