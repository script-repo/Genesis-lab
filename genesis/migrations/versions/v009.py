"""Opt-in tool-assisted courses."""

import sqlalchemy as sa
from alembic import op

revision = "009"
down_revision = "008"


def upgrade():
    op.add_column(
        "missions",
        sa.Column("workshop", sa.Boolean, nullable=False, server_default=sa.false()),
    )


def downgrade():
    op.drop_column("missions", "workshop")
