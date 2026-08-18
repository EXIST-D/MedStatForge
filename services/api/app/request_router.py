"""Deterministic request routing for the Parent Research Graph.

The router is intentionally not a free-form Agent.  It produces a typed route
from project-scoped context; a future light model may refine the route without
gaining Tool permissions.
"""

from __future__ import annotations

from app.contracts import RequestRoute


def route_request(message: str, *, has_dataset: bool, has_documents: bool) -> RequestRoute:
    text = message.lower()
    if any(token in text for token in ("执行", "运行", "分析方案", "制定方案", "统计方案", "复现", "参考这些", "参考文献")):
        return RequestRoute(
            intent="method_reproduction" if any(token in text for token in ("复现", "参考")) else "analysis_planning",
            complexity="workflow",
            required_agents=["methodology_agent", "data_explorer_agent", "statistical_planning_agent"],
            required_artifacts=["MethodProfile", "DatasetProfile", "AnalysisPlanDraft"],
            parallelizable=has_dataset and has_documents,
            rationale="研究方案需要先汇总文献方法与数据可行性，再进入确定性验证。",
        )
    if any(token in text for token in ("数据集", "变量", "缺失", "样本量", "盘点", "数据质量")):
        return RequestRoute(
            intent="data_exploration", complexity="specialist", required_agents=["data_explorer_agent"],
            required_artifacts=["DatasetProfile"], parallelizable=False, rationale="请求涉及数据结构或质量。",
        )
    if any(token in text for token in ("统计方法", "方法学", "研究设计", "论文怎么做", "方法提取")):
        return RequestRoute(
            intent="method_extraction", complexity="specialist", required_agents=["methodology_agent"],
            required_artifacts=["MethodProfile"], parallelizable=has_documents, rationale="请求需要方法学结构化提取。",
        )
    if any(token in text for token in ("文献", "检索", "证据", "引用", "论文")):
        return RequestRoute(
            intent="rag_qa", complexity="simple", required_agents=[], required_artifacts=["EvidenceBundle"],
            parallelizable=False, rationale="请求可由项目私有知识库直接回答。",
        )
    return RequestRoute(
        intent="direct_chat", complexity="simple", required_agents=[], required_artifacts=[],
        parallelizable=False, rationale="没有足够专业任务信号，保留主助手对话。",
    )
