"""Study-local event order and one source per verified example."""

import sqlalchemy as s
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "001"
down_revision = None


def upgrade():
    payload = s.JSON().with_variant(JSONB(), "postgresql")

    def id_column():
        return s.Column("id", s.String(36), primary_key=True)

    def scope():
        return s.Column(
            "study", s.String(36), s.ForeignKey("studies.id"), nullable=False
        )

    def timestamp():
        return s.Column(
            "created",
            s.DateTime(timezone=True),
            server_default=s.func.now(),
            nullable=False,
        )

    op.create_table(
        "studies",
        id_column(),
        timestamp(),
        s.Column("name", s.Text, unique=True, nullable=False),
        s.Column("seed", s.LargeBinary, nullable=False),
    )
    op.create_table(
        "agents",
        id_column(),
        scope(),
        timestamp(),
        s.Column("role", s.Text, nullable=False),
        s.UniqueConstraint("study", "role"),
    )
    op.create_table(
        "problems",
        id_column(),
        scope(),
        timestamp(),
        s.Column("sequence", s.Integer, nullable=False),
        s.Column("split", s.Text, nullable=False),
        s.Column("family", s.Text, nullable=False),
        s.Column("fingerprint", s.Text, nullable=False),
        s.Column("case_data", payload, nullable=False),
        s.Column("request", payload, nullable=False),
        s.Column("source_ids", payload, nullable=False),
        s.Column("model_id", s.Text, nullable=False),
        s.UniqueConstraint("study", "sequence"),
        s.UniqueConstraint("study", "fingerprint"),
    )
    op.create_table(
        "attempts",
        id_column(),
        timestamp(),
        s.Column(
            "problem",
            s.String(36),
            s.ForeignKey("problems.id"),
            nullable=False,
            unique=True,
        ),
        s.Column("response", s.Text, nullable=False),
        s.Column("hits", s.Integer, nullable=False),
        s.Column("usage", payload, nullable=False),
        s.CheckConstraint("hits between 0 and 12"),
    )
    op.create_table(
        "examples",
        id_column(),
        timestamp(),
        s.Column(
            "source",
            s.String(36),
            s.ForeignKey("attempts.id"),
            unique=True,
            nullable=False,
        ),
        s.Column("content", payload, nullable=False),
        s.Column("checksum", s.Text, nullable=False),
    )
    op.create_table(
        "revocations",
        id_column(),
        timestamp(),
        s.Column(
            "example",
            s.String(36),
            s.ForeignKey("examples.id"),
            unique=True,
            nullable=False,
        ),
    )
    op.create_index("recall", "problems", ["study", "split", "family", "sequence"])


def downgrade():
    for table in [
        "revocations",
        "examples",
        "attempts",
        "problems",
        "agents",
        "studies",
    ]:
        op.drop_table(table)
