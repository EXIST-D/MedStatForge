"""Explicit provider-neutral routing and safe telemetry for model calls.

The router never logs API keys, prompt input, retrieved chunks or model output.
It centralises a role's primary/fallback model, timeout and retry policy so the
Agent, RAG graph and specialists cannot drift into hidden configuration forks.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx

from app.database import ModelInvocationRecord, SessionLocal


_DEFAULT_MODEL_ENV = {
    "orchestrator": "AGENT_MODEL",
    "methodology": "AGENT_MODEL",
    "data_explorer": "FAST_MODEL",
    "statistical_planning": "AGENT_MODEL",
    "result_interpretation": "GRADE_MODEL",
    "scientific_writing": "GRADE_MODEL",
    "fast_rag": "FAST_MODEL",
    "grade_rag": "GRADE_MODEL",
    "evidence_synthesis": "FAST_MODEL",
}


@dataclass(frozen=True)
class ModelCallContext:
    project_id: str | None = None
    session_id: str | None = None
    workflow_id: str | None = None
    task_id: str | None = None


@dataclass(frozen=True)
class ModelRoute:
    role: str
    provider: str
    model: str | None
    fallback_model: str | None
    timeout_seconds: float
    max_retries: int
    max_output_tokens: int | None
    thinking_mode: str | None

    @property
    def enabled(self) -> bool:
        return bool(os.getenv("OPENAI_API_KEY", "").strip() and self.model)

    @property
    def candidates(self) -> tuple[str, ...]:
        return tuple(item for item in (self.model, self.fallback_model) if item)

    def public_dict(self) -> dict[str, object]:
        return {
            "role": self.role, "provider": self.provider, "model": self.model,
            "fallback_model": self.fallback_model, "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries, "thinking_mode": self.thinking_mode, "enabled": self.enabled,
        }


def _env_key(prefix: str, role: str) -> str:
    return f"{prefix}_{role.upper()}"


def _configured_policy(role: str) -> dict[str, object]:
    """Read one optional role-policy document without accepting credentials.

    ``MODEL_ROUTE_CONFIG_JSON`` is intentionally a deployment configuration
    value, not a database record.  It allows a local research installation to
    tune all role-specific limits through Compose while still letting explicit
    environment variables take precedence for emergency overrides.
    """
    raw = os.getenv("MODEL_ROUTE_CONFIG_JSON", "").strip()
    if not raw:
        return {}
    try:
        document = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    entry = document.get(role) if isinstance(document, dict) else None
    if not isinstance(entry, dict):
        return {}
    allowed = {"model", "fallback_model", "timeout_seconds", "max_retries", "max_output_tokens", "thinking_mode"}
    return {key: value for key, value in entry.items() if key in allowed}


def _number(value: object, fallback: float, *, integer: bool = False) -> float | int:
    try:
        parsed = int(value) if integer else float(value)
    except (TypeError, ValueError):
        return int(fallback) if integer else fallback
    return max(0, parsed)


def _thinking_mode(value: object) -> str | None:
    mode = str(value or "").strip().lower()
    return mode if mode in {"enabled", "disabled"} else None


def model_route(role: str) -> ModelRoute:
    if role not in _DEFAULT_MODEL_ENV:
        raise ValueError(f"未知模型路由角色：{role}")
    policy = _configured_policy(role)
    primary = (
        os.getenv(_env_key("MODEL_ROUTE", role), "").strip()
        or str(policy.get("model") or "").strip()
        or os.getenv(_DEFAULT_MODEL_ENV[role], "").strip()
        or None
    )
    fallback = os.getenv(_env_key("MODEL_FALLBACK", role), "").strip() or str(policy.get("fallback_model") or "").strip() or None
    timeout = _number(
        os.getenv(_env_key("MODEL_TIMEOUT", role), str(policy.get("timeout_seconds", os.getenv("MODEL_TIMEOUT_SECONDS", "20")))),
        20.0,
    )
    retries = _number(
        os.getenv(_env_key("MODEL_MAX_RETRIES", role), str(policy.get("max_retries", os.getenv("MODEL_MAX_RETRIES", "0")))),
        0,
        integer=True,
    )
    max_tokens_raw = os.getenv(
        _env_key("MODEL_MAX_OUTPUT_TOKENS", role),
        str(policy.get("max_output_tokens", os.getenv("MODEL_MAX_OUTPUT_TOKENS", ""))),
    ).strip()
    thinking_mode = _thinking_mode(
        os.getenv(
            _env_key("MODEL_THINKING", role),
            str(policy.get("thinking_mode") or ("disabled" if role == "scientific_writing" else "")),
        )
    )
    return ModelRoute(
        role=role, provider=os.getenv("MODEL_PROVIDER", "openai-compatible").strip() or "openai-compatible",
        model=primary, fallback_model=fallback, timeout_seconds=float(timeout), max_retries=int(retries),
        max_output_tokens=int(max_tokens_raw) if max_tokens_raw.isdigit() and int(max_tokens_raw) > 0 else None,
        thinking_mode=thinking_mode,
    )


def public_model_routes() -> list[dict[str, object]]:
    return [model_route(role).public_dict() for role in _DEFAULT_MODEL_ENV]


def _record(
    route: ModelRoute,
    context: ModelCallContext,
    *,
    model_name: str | None,
    prompt_key: str | None,
    prompt_version: str | None,
    status: str,
    latency_ms: int | None,
    error_code: str | None = None,
) -> None:
    """Best-effort telemetry must never make a research response fail."""
    try:
        with SessionLocal.begin() as session:
            session.add(ModelInvocationRecord(
                id=str(uuid4()), project_id=context.project_id, session_id=context.session_id,
                workflow_id=context.workflow_id, task_id=context.task_id, role=route.role,
                provider=route.provider, model_name=model_name, prompt_key=prompt_key,
                prompt_version=prompt_version, status=status, latency_ms=latency_ms,
                error_code=error_code,
                config_json=json.dumps({
                    "timeout_seconds": route.timeout_seconds, "max_retries": route.max_retries,
                    "max_output_tokens": route.max_output_tokens,
                }),
            ))
    except Exception:
        # Observability is intentionally non-blocking during database recovery.
        return


def _parse_json_object(content: object) -> dict[str, Any]:
    """Parse a provider JSON response without retaining or logging its text.

    ``response_format=json_object`` is requested, but OpenAI-compatible
    providers can still surround valid JSON with a Markdown fence or a short
    preamble.  We accept only the outer JSON object, then the specialist's
    Pydantic contract and grounding gate remain responsible for semantics.
    """
    text = str(content or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    candidate = fenced.group(1) if fenced else text
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start < 0 or end <= start:
            raise
        parsed = json.loads(candidate[start:end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("model_json_response_must_be_object")
    return parsed


def invoke_json(
    role: str,
    *,
    system: str,
    user: str,
    prompt_key: str,
    prompt_version: str,
    context: ModelCallContext | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Call an OpenAI-compatible JSON endpoint with one explicit fallback."""
    route = model_route(role)
    call_context = context or ModelCallContext()
    meta: dict[str, Any] = {
        "role": role, "model": route.model, "fallback_model": route.fallback_model,
        "applied": False, "error": None,
    }
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not route.model:
        meta["error"] = "not_configured"
        return None, meta
    endpoint = f"{os.getenv('OPENAI_BASE_URL', 'https://api.deepseek.com').rstrip('/')}/chat/completions"
    for index, model_name in enumerate(route.candidates):
        started = time.perf_counter()
        try:
            payload: dict[str, Any] = {
                "model": model_name, "temperature": 0, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            }
            if route.max_output_tokens is not None:
                payload["max_tokens"] = route.max_output_tokens
            # DeepSeek V4 defaults to reasoning mode. For a bounded structured
            # writing response this can consume the entire output budget before
            # the final JSON is emitted. Never request this vendor extension
            # from other OpenAI-compatible endpoints.
            if route.thinking_mode and "api.deepseek.com" in endpoint:
                payload["thinking"] = {"type": route.thinking_mode}
            response = httpx.post(endpoint, headers={"Authorization": f"Bearer {api_key}"}, json=payload, timeout=route.timeout_seconds)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            parsed = _parse_json_object(content)
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            _record(route, call_context, model_name=model_name, prompt_key=prompt_key, prompt_version=prompt_version, status="completed", latency_ms=elapsed_ms)
            return parsed, {**meta, "model": model_name, "applied": True, "elapsed_ms": elapsed_ms, "fallback_used": index > 0}
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            _record(route, call_context, model_name=model_name, prompt_key=prompt_key, prompt_version=prompt_version, status="failed", latency_ms=elapsed_ms, error_code=type(exc).__name__)
            meta["error"] = type(exc).__name__
    return None, meta


def invoke_text(
    role: str,
    *,
    system: str,
    user: str,
    prompt_key: str,
    prompt_version: str,
    context: ModelCallContext | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """Call a bounded text completion with the same route/fallback policy."""
    route = model_route(role)
    call_context = context or ModelCallContext()
    meta: dict[str, Any] = {"role": role, "model": route.model, "applied": False, "error": None}
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not route.model:
        meta["error"] = "not_configured"
        return None, meta
    endpoint = f"{os.getenv('OPENAI_BASE_URL', 'https://api.deepseek.com').rstrip('/')}/chat/completions"
    for index, model_name in enumerate(route.candidates):
        started = time.perf_counter()
        try:
            payload: dict[str, Any] = {
                "model": model_name, "temperature": 0.1,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            }
            if route.max_output_tokens is not None:
                payload["max_tokens"] = route.max_output_tokens
            response = httpx.post(endpoint, headers={"Authorization": f"Bearer {api_key}"}, json=payload, timeout=route.timeout_seconds)
            response.raise_for_status()
            content = str(response.json()["choices"][0]["message"]["content"]).strip()
            if not content:
                raise ValueError("empty_model_content")
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            _record(route, call_context, model_name=model_name, prompt_key=prompt_key, prompt_version=prompt_version, status="completed", latency_ms=elapsed_ms)
            return content, {**meta, "model": model_name, "applied": True, "elapsed_ms": elapsed_ms, "fallback_used": index > 0}
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            _record(route, call_context, model_name=model_name, prompt_key=prompt_key, prompt_version=prompt_version, status="failed", latency_ms=elapsed_ms, error_code=type(exc).__name__)
            meta["error"] = type(exc).__name__
    return None, meta


def chat_models(role: str):
    """Yield configured LangChain models in primary then fallback order."""
    from langchain_openai import ChatOpenAI

    route = model_route(role)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return
    for model_name in route.candidates:
        options: dict[str, Any] = {
            "model": model_name, "api_key": api_key,
            "base_url": os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com"),
            "temperature": 0, "timeout": route.timeout_seconds, "max_retries": route.max_retries,
        }
        if route.max_output_tokens is not None:
            options["max_tokens"] = route.max_output_tokens
        yield ChatOpenAI(**options), route, model_name


def record_chat_result(
    route: ModelRoute,
    context: ModelCallContext,
    *,
    model_name: str,
    prompt_key: str,
    prompt_version: str,
    started: float,
    error: Exception | None = None,
) -> None:
    _record(
        route, context, model_name=model_name, prompt_key=prompt_key, prompt_version=prompt_version,
        status="failed" if error else "completed", latency_ms=round((time.perf_counter() - started) * 1000),
        error_code=type(error).__name__ if error else None,
    )
