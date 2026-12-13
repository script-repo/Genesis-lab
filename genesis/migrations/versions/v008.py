"""Preserve existing missions when adding curriculum practice."""

import sqlalchemy as sa
from alembic import op

revision = "008"
down_revision = "007"


def upgrade():
    op.add_column(
        "missions",
        sa.Column("curriculum", sa.Boolean, nullable=False, server_default=sa.false()),
    )


def downgrade():
    op.drop_column("missions", "curriculum")
