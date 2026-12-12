"""Study-scoped neural checkpoints and verified import provenance."""

import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    for name in ("learners", "transfers"):
        op.create_table(
            name,
            sa.Column(
                "study", sa.String(36), sa.ForeignKey("studies.id"), primary_key=True
            ),
            sa.Column("state", sa.JSON, nullable=False),
            sa.Column(
                "created",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )


def downgrade():
    op.drop_table("transfers")
    op.drop_table("learners")
