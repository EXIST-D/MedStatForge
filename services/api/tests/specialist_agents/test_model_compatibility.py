from __future__ import annotations

import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage
from pydantic import BaseModel

from app.specialist_agents.base import SpecialistDefinition, SpecialistWorkingState, invoke_structured_model


class _ProviderProbe(BaseModel):
    value: str


class _RejectedStructuredEndpoint:
    def invoke(self, _messages):
        raise RuntimeError("response_format is unavailable")


class _TextJsonFallbackModel:
    def with_structured_output(self, _schema):
        return _RejectedStructuredEndpoint()

    def invoke(self, _messages):
        return AIMessage(content='{"value":"fallback-ok"}')


class StructuredModelCompatibilityTests(unittest.TestCase):
    def test_uses_plain_json_when_provider_rejects_structured_response_format(self) -> None:
        definition = SpecialistDefinition(
            agent_type="probe",
            display_name="Probe",
            purpose="test provider compatibility",
            system_prompt="Return JSON only.",
            allowed_tools=(),
            output_schema="ProviderProbe",
            model_env="AGENT_MODEL",
            model_role="methodology",
            prompt_key="methodology_agent",
        )
        state = SpecialistWorkingState(task_id="task-1", project_id="project-1", agent_type="probe")
        route = object()

        with patch("app.specialist_agents.base.chat_models", return_value=[(_TextJsonFallbackModel(), route, "provider-model")]), patch(
            "app.specialist_agents.base.record_chat_result"
        ):
            result, metadata = invoke_structured_model(
                definition,
                _ProviderProbe,
                question="Can the provider return JSON?",
                payload={"scope": "test"},
                state=state,
            )

        self.assertEqual(result, _ProviderProbe(value="fallback-ok"))
        self.assertTrue(state.model_applied)
        self.assertEqual(metadata["transport"], "plain_json_fallback")

