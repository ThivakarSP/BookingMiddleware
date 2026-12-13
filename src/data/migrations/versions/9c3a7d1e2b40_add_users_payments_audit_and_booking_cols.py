"""Add users, payments, audit_logs, and booking quantity/idempotency_key columns

Revision ID: 9c3a7d1e2b40
Revises: 47afed2063f4
Create Date: 2026-12-13 11:36:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9c3a7d1e2b40'
down_revision: Union[str, Sequence[str], None] = '47afed2063f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema idempotently."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if 'bookings' in existing_tables:
        booking_cols = {col['name'] for col in inspector.get_columns('bookings')}
        booking_indexes = {idx['name'] for idx in inspector.get_indexes('bookings')}

        if 'quantity' not in booking_cols or 'idempotency_key' not in booking_cols:
            with op.batch_alter_table('bookings') as batch_op:
                if 'quantity' not in booking_cols:
                    batch_op.add_column(
                        sa.Column('quantity', sa.Integer(), nullable=True, server_default=sa.text('1'))
                    )
                if 'idempotency_key' not in booking_cols:
                    batch_op.add_column(
                        sa.Column('idempotency_key', sa.String(length=128), nullable=True)
                    )

        if 'ix_bookings_idempotency_key' not in booking_indexes:
            op.create_index('ix_bookings_idempotency_key', 'bookings', ['idempotency_key'], unique=False)

    if 'users' not in existing_tables:
        op.create_table(
            'users',
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.Column('email', sa.String(length=255), nullable=False),
            sa.Column('name', sa.String(length=255), nullable=False),
            sa.Column('password_hash', sa.String(length=255), nullable=False),
            sa.Column('role', sa.String(length=32), nullable=False, server_default='customer'),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_users_email', 'users', ['email'], unique=True)

    if 'payments' not in existing_tables:
        op.create_table(
            'payments',
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.Column('booking_id', sa.Uuid(), nullable=False),
            sa.Column('user_id', sa.String(length=100), nullable=False),
            sa.Column('amount', sa.Float(), nullable=False),
            sa.Column('currency', sa.String(length=10), nullable=False, server_default='USD'),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='pending'),
            sa.Column('provider_ref', sa.String(length=255), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
            sa.ForeignKeyConstraint(['booking_id'], ['bookings.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_payments_booking_id', 'payments', ['booking_id'], unique=False)
        op.create_index('ix_payments_user_id', 'payments', ['user_id'], unique=False)

    if 'audit_logs' not in existing_tables:
        op.create_table(
            'audit_logs',
            sa.Column('id', sa.Uuid(), nullable=False),
            sa.Column('actor_id', sa.String(length=100), nullable=False),
            sa.Column('actor_role', sa.String(length=32), nullable=False),
            sa.Column('action', sa.String(length=100), nullable=False),
            sa.Column('target_type', sa.String(length=100), nullable=False),
            sa.Column('target_id', sa.String(length=128), nullable=True),
            sa.Column('details', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_audit_logs_actor_id', 'audit_logs', ['actor_id'], unique=False)
        op.create_index('ix_audit_logs_action', 'audit_logs', ['action'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if 'audit_logs' in existing_tables:
        op.drop_index('ix_audit_logs_action', table_name='audit_logs')
        op.drop_index('ix_audit_logs_actor_id', table_name='audit_logs')
        op.drop_table('audit_logs')

    if 'payments' in existing_tables:
        op.drop_index('ix_payments_user_id', table_name='payments')
        op.drop_index('ix_payments_booking_id', table_name='payments')
        op.drop_table('payments')

    if 'users' in existing_tables:
        op.drop_index('ix_users_email', table_name='users')
        op.drop_table('users')

    if 'bookings' in existing_tables:
        booking_cols = {col['name'] for col in inspector.get_columns('bookings')}
        booking_indexes = {idx['name'] for idx in inspector.get_indexes('bookings')}
        if 'ix_bookings_idempotency_key' in booking_indexes:
            op.drop_index('ix_bookings_idempotency_key', table_name='bookings')
        if 'quantity' in booking_cols or 'idempotency_key' in booking_cols:
            with op.batch_alter_table('bookings') as batch_op:
                if 'idempotency_key' in booking_cols:
                    batch_op.drop_column('idempotency_key')
                if 'quantity' in booking_cols:
                    batch_op.drop_column('quantity')
