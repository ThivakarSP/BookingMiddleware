"""Preserve unresolvable historical SQLite fraud-score booking references."""
from alembic import op
import sqlalchemy as sa

revision = "37d6ab14ce90"
down_revision = "9c3a7d1e2b40"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "legacy_fraud_booking_references",
        sa.Column("fraud_score_id", sa.Uuid(), sa.ForeignKey("fraud_scores.id"), primary_key=True),
        sa.Column("original_booking_id", sa.Uuid(), nullable=False),
    )


def downgrade():
    op.drop_table("legacy_fraud_booking_references")

