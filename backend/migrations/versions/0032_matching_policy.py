"""Store the tie-break chosen when the round opens."""
from alembic import op

revision = "0032_matching_policy"
down_revision = "0031_live_events"


def upgrade():
    op.execute("""
        ALTER TABLE rounds ADD COLUMN objective text NOT NULL DEFAULT 'satisfaction'
        CHECK (objective IN ('participation', 'satisfaction', 'fairness'))
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM rounds WHERE objective <> 'satisfaction') THEN
                RAISE EXCEPTION 'Cannot discard non-default matching policies';
            END IF;
        END $$;
    """)
    op.drop_column("rounds", "objective")
