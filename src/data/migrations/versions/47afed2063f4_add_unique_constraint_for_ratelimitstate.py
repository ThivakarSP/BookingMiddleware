"""Add unique constraint for RateLimitState

Revision ID: 47afed2063f4
Revises: ea9d10539fb0
Create Date: 2026-07-19 08:22:37.815448

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '47afed2063f4'
down_revision: Union[str, Sequence[str], None] = 'ea9d10539fb0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('rate_limit_states') as batch_op:
        batch_op.create_unique_constraint('uq_scope_scope_key', ['scope', 'scope_key'])


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('rate_limit_states') as batch_op:
        batch_op.drop_constraint('uq_scope_scope_key', type_='unique')
