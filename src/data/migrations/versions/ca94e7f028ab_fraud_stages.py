"""Store hybrid fraud decisions while preserving historical scores."""
from alembic import op
import sqlalchemy as sa

revision = "ca94e7f028ab"
down_revision = "37d6ab14ce90"
branch_labels = depends_on = None


def upgrade():
    for name, kind in [("ml_score", sa.Float()), ("scoring_stage", sa.String(32)), ("ml_details", sa.JSON())]:
        op.add_column("fraud_scores", sa.Column(name, kind, nullable=True))


def downgrade():
    with op.batch_alter_table("fraud_scores") as batch:
        for name in ("ml_details", "scoring_stage", "ml_score"):
            batch.drop_column(name)
