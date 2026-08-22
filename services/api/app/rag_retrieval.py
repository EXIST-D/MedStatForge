"""Private project-scoped hybrid retrieval, auto-merging and optional rerank."""
from __future__ import annotations

import os
import re
import time
import hashlib
from collections import defaultdict
from typing import Any

import httpx

from app.rag_embedding import embed
from app.rag_cache import cache_key, get as cache_get, set as cache_set

TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "8"))
CANDIDATE_K = int(os.getenv("RETRIEVAL_CANDIDATE_K", "30"))
AUTO_MERGE_THRESHOLD = int(os.getenv("AUTO_MERGE_THRESHOLD", "2"))


def _lexical_terms(text: str) -> set[str]:
    """Keep a dependency-free Chinese fallback useful while Milvus is unavailable."""
    terms = set(re.findall(r"[a-z0-9_]+", text.lower()))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    terms.update(chinese[index:index + 2] for index in range(max(0, len(chinese) - 1)))
    terms.update(chinese)
    return {term for term in terms if term}


def _rerank(query: str, docs: list[dict[str, Any]], top_k: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    endpoint = os.getenv("RERANK_BINDING_HOST", "").strip().rstrip("/")
    model = os.getenv("RERANK_MODEL", "").strip()
    meta: dict[str, Any] = {"rerank_enabled": bool(endpoint and model), "rerank_applied": False, "rerank_model": model or None, "rerank_error": None, "rerank_min_score": float(os.getenv("RERANK_MIN_SCORE", "0"))}
    if not meta["rerank_enabled"] or not docs:
        return docs[:top_k], meta
    url = endpoint if endpoint.endswith("/v1/rerank") else f"{endpoint}/v1/rerank"
    try:
        response = httpx.post(url, headers={"Authorization": f"Bearer {os.getenv('RERANK_API_KEY', '')}"}, json={"model": model, "query": query, "documents": [doc["text"] for doc in docs], "top_n": top_k}, timeout=float(os.getenv("RERANK_TIMEOUT_SECONDS", "5")))
        response.raise_for_status(); payload = response.json(); ranked: list[dict[str, Any]] = []
        for item in payload.get("results", []):
            score = float(item.get("relevance_score", item.get("score", 0))); index = int(item["index"])
            if score >= meta["rerank_min_score"] and 0 <= index < len(docs): ranked.append({**docs[index], "rerank_score": score})
        meta["rerank_applied"] = True
        return ranked[:top_k] or docs[:top_k], meta
    except Exception as exc:
        meta["rerank_error"] = type(exc).__name__
        return docs[:top_k], meta


def _merge_one_level(docs: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for doc in docs:
        parent = str(doc.get("parent_chunk_id", ""))
        if parent:
            groups[parent].append(doc)
    replace = {parent: children for parent, children in groups.items() if len(children) >= AUTO_MERGE_THRESHOLD and parent in by_id}
    output: list[dict[str, Any]] = []; used: set[str] = set()
    for doc in docs:
        parent = str(doc.get("parent_chunk_id", ""))
        if parent in replace:
            if parent not in used:
                children = replace[parent]
                output.append({**by_id[parent], "score": max(float(child.get("score", 0)) for child in children), "merged_from_children": True, "merged_child_count": len(children)})
                used.add(parent)
        else:
            output.append(doc)
    return output, sum(len(value) for value in replace.values())


def _auto_merge(docs: list[dict[str, Any]], all_chunks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Promote repeated sibling evidence L3→L2, then L2→L1."""
    by_id = {str(item["id"]): item for item in all_chunks}
    merged, l3_to_l2 = _merge_one_level(docs, by_id)
    merged, l2_to_l1 = _merge_one_level(merged, by_id)
    replaced = l3_to_l2 + l2_to_l1
    return merged, {"auto_merge_enabled": True, "auto_merge_threshold": AUTO_MERGE_THRESHOLD, "auto_merge_applied": bool(replaced), "auto_merge_replaced_chunks": replaced, "auto_merge_steps": int(l3_to_l2 > 0) + int(l2_to_l1 > 0), "post_merge_candidate_count": len(merged)}


def retrieve(
    project_id: str, query: str, all_chunks: list[dict[str, Any]], *, top_k: int = TOP_K, index_collection: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    started = time.perf_counter(); leaves = [item for item in all_chunks if int(item.get("chunk_level", 3)) == 3]
    by_id = {str(item["id"]): item for item in all_chunks}
    lineage = "|".join(sorted(str(item.get("id") or "") for item in leaves))
    chunk_signature = hashlib.sha256(lineage.encode("utf-8")).hexdigest()
    key = cache_key(project_id=project_id, query=query, index_collection=index_collection, chunk_signature=chunk_signature)
    cached = cache_get(key)
    if cached:
        # The cache contains only chunk IDs/scores. Hydration happens from the
        # authoritative project-scoped chunk list, so no source text is put in
        # Redis and no embedding request is needed on this path.
        meta: dict[str, Any] = {
            "embedding_mode": "cache_not_required", "embedding_model": os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3"),
            "retrieval_pipeline": "milvus_native_hybrid_merge_rerank", "candidate_k": max(CANDIDATE_K, top_k),
            "retrieval_top_k": top_k, "leaf_retrieve_level": 3, "retrieval_mode": "cache", "recall_count": 0,
        }
        docs = [{**by_id.get(str(item["id"]), {}), "score": float(item.get("score", 0))} for item in cached if str(item["id"]) in by_id]
        meta.update({"retrieval_mode": "cache", "cache_hit": True, "index_collection": index_collection})
    else:
        vectors, embedding_meta = embed([query])
        meta = {**embedding_meta, "retrieval_pipeline": "milvus_native_hybrid_merge_rerank", "candidate_k": max(CANDIDATE_K, top_k), "retrieval_top_k": top_k, "leaf_retrieve_level": 3, "retrieval_mode": "failed", "recall_count": 0}
        try:
            from app.milvus_store import native_hybrid_search
            docs = native_hybrid_search(project_id, query, vectors[0], limit=max(CANDIDATE_K, top_k), collection_name=index_collection)
            meta["retrieval_mode"] = "native_hybrid"
            meta["index_collection"] = index_collection
        except Exception as exc:
            # Exact lexical fallback is project-local and preserves the isolation filter.
            terms = _lexical_terms(query)
            docs = [{**item, "score": sum(term in str(item["text"]).lower() for term in terms)} for item in leaves]
            docs = [item for item in docs if item["score"] > 0]
            docs.sort(key=lambda item: item["score"], reverse=True)
            meta["retrieval_mode"] = "lexical_fallback"; meta["retrieval_error"] = type(exc).__name__
        cache_set(key, docs)
        meta["cache_hit"] = False
    # Milvus only returns indexed fields. PostgreSQL is authoritative for the
    # complete page/lineage metadata used by citations and auto-merging.
    docs = [{**by_id.get(str(item.get("id")), {}), **item} for item in docs]
    meta["recall_count"] = len(docs); merged, merge_meta = _auto_merge(docs, all_chunks); ranked, rerank_meta = _rerank(query, merged, top_k); meta.update(merge_meta); meta.update(rerank_meta); meta["post_rerank_count"] = len(ranked); meta["retrieval_empty"] = not ranked; meta["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    return ranked, meta
