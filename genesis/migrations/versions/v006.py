"""Retrieval preference is independent of permanent revocation."""

import sqlalchemy as sa
from alembic import op

revision = "006"
down_revision = "005"


def upgrade():
    op.add_column(
        "examples",
        sa.Column("archived", sa.Boolean, nullable=False, server_default=sa.false()),
    )


def downgrade():
    op.drop_column("examples", "archived")
