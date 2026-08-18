"""Registry and stable dispatch boundary for specialist agents."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import data_explorer, methodology, planning, result_interpretation, scientific_writing
from .base import SpecialistContext, SpecialistDefinition, SpecialistRun


SPECIALIST_DEFINITIONS: dict[str, SpecialistDefinition] = {
    methodology.DEFINITION.agent_type: methodology.DEFINITION,
    data_explorer.DEFINITION.agent_type: data_explorer.DEFINITION,
    planning.DEFINITION.agent_type: planning.DEFINITION,
    result_interpretation.DEFINITION.agent_type: result_interpretation.DEFINITION,
    scientific_writing.DEFINITION.agent_type: scientific_writing.DEFINITION,
}


def list_specialists() -> list[dict[str, Any]]:
    return [
        {
            "agent_type": definition.agent_type,
            "display_name": definition.display_name,
            "purpose": definition.purpose,
            "allowed_tools": list(definition.allowed_tools),
            "output_schema": definition.output_schema,
            "model_env": definition.model_env,
        }
        for definition in SPECIALIST_DEFINITIONS.values()
    ]


def run_specialist(
    agent_type: str,
    context: SpecialistContext,
    *,
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> SpecialistRun[Any]:
    if agent_type == methodology.DEFINITION.agent_type:
        return methodology.run(context, on_step=on_step)
    if agent_type == data_explorer.DEFINITION.agent_type:
        return data_explorer.run(context, on_step=on_step)
    if agent_type == planning.DEFINITION.agent_type:
        return planning.run(context, on_step=on_step)
    if agent_type == result_interpretation.DEFINITION.agent_type:
        return result_interpretation.run(context, on_step=on_step)
    if agent_type == scientific_writing.DEFINITION.agent_type:
        return scientific_writing.run(context, on_step=on_step)
    raise ValueError(f"未知 Specialist Agent：{agent_type}")
