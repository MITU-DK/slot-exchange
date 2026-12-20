"""Queue one organizer-requested preview per round version."""
from alembic import op

revision = "0027_preview_jobs"
down_revision = "0026_waitlist"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE preview_jobs (
            round_id uuid REFERENCES rounds(id) ON DELETE CASCADE,
            version integer NOT NULL,
            organizer text NOT NULL,
            run_at timestamptz NOT NULL,
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
            generation integer NOT NULL DEFAULT 0,
            state text NOT NULL DEFAULT 'queued'
                CHECK (state IN ('queued','done','stale','dead','cancelled')),
            PRIMARY KEY (round_id, version)
        )
    """)
    op.execute("CREATE INDEX preview_due ON preview_jobs(run_at, round_id) WHERE state='queued'")


def downgrade() -> None:
    op.drop_table("preview_jobs")
