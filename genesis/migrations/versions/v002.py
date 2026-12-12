"""Persistent bounded formula practice jobs and worker lease diagnostics."""

import sqlalchemy as s
from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.create_table(
        "missions",
        s.Column("study", s.String(36), s.ForeignKey("studies.id"), primary_key=True),
        s.Column("profile", s.JSON, nullable=False),
        s.Column("status", s.Text, nullable=False),
        s.Column("calls", s.Integer, nullable=False),
        s.Column("errors", s.Integer, nullable=False),
        s.Column("message", s.Text, nullable=False),
        s.Column("due", s.Float, nullable=False),
        s.Column("deadline", s.Float),
        s.Column("inflight", s.String(36)),
    )
    op.create_table(
        "runtime",
        s.Column("key", s.Text, primary_key=True),
        s.Column("value", s.JSON, nullable=False),
    )
    op.bulk_insert(
        s.table("runtime", s.column("key", s.Text), s.column("value", s.JSON)),
        [{"key": "profile", "value": {}}, {"key": "heartbeat", "value": 0}],
    )


def downgrade():
    op.drop_table("runtime")
    op.drop_table("missions")
