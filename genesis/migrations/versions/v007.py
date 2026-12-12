"""Opt-in agent populations and pinned case assignments."""

import sqlalchemy as sa
from alembic import op

revision = "007"
down_revision = "006"


def upgrade():
    op.add_column(
        "missions",
        sa.Column("population", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column("problems", sa.Column("delegation", sa.JSON))


def downgrade():
    op.drop_column("problems", "delegation")
    op.drop_column("missions", "population")
