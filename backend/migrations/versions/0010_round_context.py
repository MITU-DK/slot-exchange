"""Preserve legacy interview rounds while adding campus event details."""

from alembic import op

revision = "0010_round_context"
down_revision = "0009_cancel_round"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE rounds
        ADD COLUMN activity_type text NOT NULL DEFAULT 'interview'
            CHECK (activity_type IN ('interview', 'lab', 'viva', 'presentation',
                                     'mentorship', 'workshop', 'office_hours')),
        ADD COLUMN venue varchar(120) NOT NULL DEFAULT '',
        ADD COLUMN instructions varchar(600) NOT NULL DEFAULT ''
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE rounds DROP COLUMN instructions, DROP COLUMN venue, DROP COLUMN activity_type")
