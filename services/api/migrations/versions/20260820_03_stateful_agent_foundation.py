"""Add durable project/session state, event, prompt and model telemetry.

Revision ID: 20260820_03
Revises: 20260818_02
"""

from alembic import op
import sqlalchemy as sa


revision = "20260820_03"
down_revision = "20260818_02"
branch_labels = None
depends_on = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    bind = op.get_bind()
    existing = {item["name"] for item in sa.inspect(bind).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "project_state_snapshots" not in tables:
        op.create_table(
            "project_state_snapshots",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("state_json", sa.Text(), nullable=False),
            sa.Column("state_sha256", sa.String(length=64), nullable=False),
            sa.Column("reason", sa.String(length=80), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "revision", name="uq_project_state_snapshot_revision"),
        )
    _create_index_if_missing("ix_project_state_snapshots_project_id", "project_state_snapshots", ["project_id"])

    if "workflow_events" not in tables:
        op.create_table(
            "workflow_events",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("session_id", sa.String(length=36), sa.ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("workflow_id", sa.String(length=36), sa.ForeignKey("research_workflows.id", ondelete="SET NULL"), nullable=True),
            sa.Column("task_id", sa.String(length=64), nullable=True),
            sa.Column("agent_type", sa.String(length=64), nullable=True),
            sa.Column("event_type", sa.String(length=80), nullable=False),
            sa.Column("schema_version", sa.String(length=40), nullable=False, server_default="sse-event/v1"),
            sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("user_visible", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_workflow_events_project_id", ["project_id"]),
        ("ix_workflow_events_session_id", ["session_id"]),
        ("ix_workflow_events_workflow_id", ["workflow_id"]),
        ("ix_workflow_events_task_id", ["task_id"]),
        ("ix_workflow_events_agent_type", ["agent_type"]),
        ("ix_workflow_events_event_type", ["event_type"]),
    ):
        _create_index_if_missing(name, "workflow_events", columns)

    if "prompt_definitions" not in tables:
        op.create_table(
            "prompt_definitions",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("prompt_key", sa.String(length=80), nullable=False),
            sa.Column("version", sa.String(length=40), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("prompt_key", "version", name="uq_prompt_definition_version"),
        )
    _create_index_if_missing("ix_prompt_definitions_prompt_key", "prompt_definitions", ["prompt_key"])

    if "model_invocations" not in tables:
        op.create_table(
            "model_invocations",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
            sa.Column("session_id", sa.String(length=36), sa.ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("workflow_id", sa.String(length=36), sa.ForeignKey("research_workflows.id", ondelete="SET NULL"), nullable=True),
            sa.Column("task_id", sa.String(length=64), nullable=True),
            sa.Column("role", sa.String(length=64), nullable=False),
            sa.Column("provider", sa.String(length=40), nullable=False, server_default="openai-compatible"),
            sa.Column("model_name", sa.String(length=160), nullable=True),
            sa.Column("prompt_key", sa.String(length=80), nullable=True),
            sa.Column("prompt_version", sa.String(length=40), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("latency_ms", sa.Integer(), nullable=True),
            sa.Column("error_code", sa.String(length=80), nullable=True),
            sa.Column("config_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_model_invocations_project_id", ["project_id"]),
        ("ix_model_invocations_session_id", ["session_id"]),
        ("ix_model_invocations_workflow_id", ["workflow_id"]),
        ("ix_model_invocations_task_id", ["task_id"]),
        ("ix_model_invocations_role", ["role"]),
    ):
        _create_index_if_missing(name, "model_invocations", columns)

    _add_column_if_missing("research_sessions", sa.Column("active_workflow_id", sa.String(length=36), nullable=True))
    _add_column_if_missing("research_sessions", sa.Column("active_task_id", sa.String(length=64), nullable=True))
    _add_column_if_missing("research_sessions", sa.Column("current_intent", sa.String(length=64), nullable=True))
    _add_column_if_missing("research_sessions", sa.Column("selected_dataset_id", sa.String(length=36), nullable=True))
    _add_column_if_missing("research_sessions", sa.Column("selected_plan_id", sa.String(length=36), nullable=True))
    _add_column_if_missing("research_sessions", sa.Column("selected_resource_ids_json", sa.Text(), nullable=False, server_default="[]"))
    _add_column_if_missing("research_sessions", sa.Column("recent_artifact_refs_json", sa.Text(), nullable=False, server_default="[]"))
    for name, columns in (
        ("ix_research_sessions_active_workflow_id", ["active_workflow_id"]),
        ("ix_research_sessions_active_task_id", ["active_task_id"]),
        ("ix_research_sessions_current_intent", ["current_intent"]),
        ("ix_research_sessions_selected_dataset_id", ["selected_dataset_id"]),
        ("ix_research_sessions_selected_plan_id", ["selected_plan_id"]),
    ):
        _create_index_if_missing(name, "research_sessions", columns)

    _add_column_if_missing("artifact_versions", sa.Column("reason", sa.String(length=80), nullable=False, server_default="unspecified"))
    _add_column_if_missing("artifact_versions", sa.Column("schema_version", sa.String(length=40), nullable=False, server_default="artifact/v1"))


def downgrade() -> None:
    # This is suitable for fresh local/test databases. Production rollback uses
    # a forward migration, preserving the append-only audit history.
    for table, indexes in (
        ("model_invocations", ("ix_model_invocations_role", "ix_model_invocations_task_id", "ix_model_invocations_workflow_id", "ix_model_invocations_session_id", "ix_model_invocations_project_id")),
        ("prompt_definitions", ("ix_prompt_definitions_prompt_key",)),
        ("workflow_events", ("ix_workflow_events_event_type", "ix_workflow_events_agent_type", "ix_workflow_events_task_id", "ix_workflow_events_workflow_id", "ix_workflow_events_session_id", "ix_workflow_events_project_id")),
        ("project_state_snapshots", ("ix_project_state_snapshots_project_id",)),
    ):
        if table in sa.inspect(op.get_bind()).get_table_names():
            for index in indexes:
                op.drop_index(index, table_name=table)
            op.drop_table(table)
