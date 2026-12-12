"""Freeze practice routes and keep a durable external allowance ledger."""

import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.add_column("missions", sa.Column("routing", sa.JSON))
    op.add_column("problems", sa.Column("plan", sa.JSON))
    op.create_table(
        "allowances",
        sa.Column(
            "problem", sa.String(36), sa.ForeignKey("problems.id"), primary_key=True
        ),
        sa.Column("pool", sa.Text, nullable=False, index=True),
        sa.Column("started", sa.Float, nullable=False),
        sa.Column("until", sa.Float, nullable=False),
        sa.Column("tokens", sa.BigInteger, nullable=False),
        sa.Column("cost", sa.BigInteger, nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
    )
    op.bulk_insert(
        sa.table("runtime", sa.column("key", sa.Text), sa.column("value", sa.JSON)),
        [{"key": "quota", "value": 0}],
    )


def downgrade():
    op.execute("DELETE FROM runtime WHERE key='quota'")
    op.drop_table("allowances")
    op.drop_column("problems", "plan")
    op.drop_column("missions", "routing")
