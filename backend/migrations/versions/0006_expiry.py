"""Keep the worker's ordered scan limited to pending proposals."""

from alembic import op

revision = "0006_expiry"
down_revision = "0005_finalize"


def upgrade() -> None:
    op.execute("""
        CREATE INDEX pending_by_deadline ON proposals (expires_at, id)
        WHERE state = 'pending'
    """)


def downgrade() -> None:
    op.drop_index("pending_by_deadline", table_name="proposals")
