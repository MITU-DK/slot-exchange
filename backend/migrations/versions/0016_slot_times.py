"""A slot can have a real half-open time interval independent of its label."""

from alembic import op

revision = "0016_slot_times"
down_revision = "0015_organization_history"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE slots ADD COLUMN starts_at timestamptz, ADD COLUMN ends_at timestamptz,
            ADD CONSTRAINT slot_interval CHECK (
                (starts_at IS NULL AND ends_at IS NULL) OR
                (starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at)
            )
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE slots DROP COLUMN ends_at, DROP COLUMN starts_at")
