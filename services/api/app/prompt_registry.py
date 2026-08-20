"""Persistence adapter for the immutable, code-owned prompt registry."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select

from app.database import PromptDefinitionRecord
from app.prompts import PROMPTS, prompt_descriptors


def sync_prompt_definitions(session) -> None:
    """Idempotently register reviewed prompt versions without editing history."""
    for spec in PROMPTS.values():
        existing = session.scalar(
            select(PromptDefinitionRecord).where(
                PromptDefinitionRecord.prompt_key == spec.key,
                PromptDefinitionRecord.version == spec.version,
            )
        )
        if existing is None:
            session.add(PromptDefinitionRecord(
                id=str(uuid4()), prompt_key=spec.key, version=spec.version,
                content_sha256=spec.sha256, body=spec.body, status="active",
            ))
        elif existing.content_sha256 != spec.sha256:
            # A version is immutable. Changing body text requires a deliberate
            # source-level version bump, never a silent database mutation.
            raise RuntimeError(f"prompt {spec.key}:{spec.version} 与已登记内容不一致，请递增版本号")


def prompt_configuration(session) -> list[dict[str, str]]:
    """Return source descriptors only; prompt bodies stay available to auditors in DB."""
    sync_prompt_definitions(session)
    return prompt_descriptors()
