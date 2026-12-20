"""Direct-only choices and independent, versioned faculty reviews."""

from alembic import op

revision = "0024_exchange_conditions"
down_revision = "0023_market"


def upgrade() -> None:
    op.execute("ALTER TABLE preferences ADD COLUMN pair_only boolean NOT NULL DEFAULT false")
    op.execute("""
        ALTER TABLE rounds ADD COLUMN requires_faculty boolean NOT NULL DEFAULT false
            CHECK (NOT requires_faculty OR section_id IS NOT NULL)
    """)
    op.execute("""
        CREATE TABLE faculty_reviews (
            round_id uuid PRIMARY KEY REFERENCES rounds(id),
            version integer NOT NULL,
            grant_id uuid NOT NULL REFERENCES section_delegates(id) ON DELETE CASCADE,
            approved_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("""
        CREATE FUNCTION withdraw_review() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE proposals SET state = 'invalidated'
            WHERE round_id = OLD.round_id AND snapshot_version = OLD.version AND state = 'pending';
            RETURN OLD;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER invalidate_without_review AFTER DELETE ON faculty_reviews
        FOR EACH ROW EXECUTE FUNCTION withdraw_review()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM rounds WHERE requires_faculty)
                OR EXISTS (SELECT FROM preferences WHERE pair_only) THEN
                RAISE EXCEPTION 'Cannot discard active consent conditions';
            END IF;
        END $$
    """)
    op.drop_table("faculty_reviews")
    op.execute("DROP FUNCTION withdraw_review()")
    op.drop_column("rounds", "requires_faculty")
    op.drop_column("preferences", "pair_only")
