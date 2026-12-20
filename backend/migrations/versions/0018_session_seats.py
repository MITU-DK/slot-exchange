"""Group separately owned seats into exchangeable sessions."""

from alembic import op

revision = "0018_session_seats"
down_revision = "0017_schedule_conflicts"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE slots ADD COLUMN session_name varchar(100)
            CHECK (session_name IS NULL OR btrim(session_name) <> '')
    """)
    op.execute("CREATE INDEX session_seats ON slots (round_id, session_name) WHERE session_name IS NOT NULL")


def downgrade() -> None:
    op.drop_column("slots", "session_name")
