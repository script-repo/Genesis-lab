"""Optional evolution sessions. Existing missions remain practice-only."""

import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.create_table(
        "evolution",
        sa.Column(
            "study", sa.String(36), sa.ForeignKey("missions.study"), primary_key=True
        ),
        sa.Column("state", sa.JSON, nullable=False),
    )
    op.create_table(
        "panels",
        sa.Column(
            "study", sa.String(36), sa.ForeignKey("evolution.study"), primary_key=True
        ),
        sa.Column("number", sa.Integer, primary_key=True),
        sa.Column("data", sa.JSON, nullable=False),
    )


def downgrade():
    op.drop_table("panels")
    op.drop_table("evolution")
