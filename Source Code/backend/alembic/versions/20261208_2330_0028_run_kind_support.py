"""agent_runs.kind: add 'support' (the AI Support Assistant is traced like every agent).

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-08 23:30:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_agent_runs_kind_valid"
OLD = "'icp_build', 'sourcing', 'scoring', 'enrichment', 'outreach_tick', 'reply', 'feedback'"


def upgrade() -> None:
    op.execute(f"ALTER TABLE agent_runs DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(f"ALTER TABLE agent_runs ADD CONSTRAINT {NAME} CHECK (kind IN ({OLD}, 'support'))")


def downgrade() -> None:
    op.execute("DELETE FROM agent_runs WHERE kind = 'support'")
    op.execute(f"ALTER TABLE agent_runs DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(f"ALTER TABLE agent_runs ADD CONSTRAINT {NAME} CHECK (kind IN ({OLD}))")
