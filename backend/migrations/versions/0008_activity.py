"""Record private round activity in the transaction that changes the round."""

from alembic import op

revision = "0008_activity"
down_revision = "0007_round_title"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE round_activity (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            round_id uuid NOT NULL,
            owner text NOT NULL,
            kind text NOT NULL CHECK (kind IN (
                'assigned', 'offered', 'unmatched', 'confirmed', 'declined', 'expired', 'invalidated'
            )),
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            read_at timestamptz,
            UNIQUE (round_id, owner, kind),
            FOREIGN KEY (round_id, owner) REFERENCES assignments(round_id, owner)
        )
    """)
    op.execute("""
        CREATE FUNCTION log_round_activity() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME = 'assignments' THEN
                INSERT INTO round_activity (round_id, owner, kind)
                VALUES (NEW.round_id, NEW.owner, 'assigned');
            ELSIF TG_TABLE_NAME = 'rounds' THEN
                -- AFTER triggers run once the publication statement has inserted all members.
                INSERT INTO round_activity (round_id, owner, kind)
                SELECT a.round_id, a.owner,
                       CASE WHEN m.owner IS NULL THEN 'unmatched' ELSE 'offered' END
                FROM assignments a LEFT JOIN proposal_members m USING (round_id, owner)
                WHERE a.round_id = NEW.id;
            ELSE
                INSERT INTO round_activity (round_id, owner, kind)
                SELECT round_id, owner, NEW.state FROM proposal_members WHERE proposal_id = NEW.id;
            END IF;
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER log_assignment AFTER INSERT ON assignments
        FOR EACH ROW EXECUTE FUNCTION log_round_activity()
    """)
    op.execute("""
        CREATE TRIGGER log_publication AFTER UPDATE OF phase ON rounds
        FOR EACH ROW WHEN (OLD.phase <> 'published' AND NEW.phase = 'published')
        EXECUTE FUNCTION log_round_activity()
    """)
    op.execute("""
        CREATE TRIGGER log_outcome AFTER UPDATE OF state ON proposals
        FOR EACH ROW WHEN (OLD.state = 'pending' AND NEW.state <> 'pending')
        EXECUTE FUNCTION log_round_activity()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER log_outcome ON proposals")
    op.execute("DROP TRIGGER log_publication ON rounds")
    op.execute("DROP TRIGGER log_assignment ON assignments")
    op.execute("DROP FUNCTION log_round_activity()")
    op.drop_table("round_activity")
