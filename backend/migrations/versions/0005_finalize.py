"""Finalize a unanimous proposal in the final vote's transaction."""

from alembic import op

revision = "0005_finalize"
down_revision = "0004_votes"


def upgrade() -> None:
    op.execute("ALTER FUNCTION cast_vote(uuid, text, text) RENAME TO record_vote")
    op.execute("""
        CREATE FUNCTION cast_vote(pid uuid, actor text, choice text) RETURNS text
        LANGUAGE plpgsql AS $$
        DECLARE
            outcome text;
            deadline timestamptz;
            member_count integer;
            changed integer;
        BEGIN
            -- record_vote locks this proposal until the caller commits.
            outcome := record_vote(pid, actor, choice);
            IF outcome NOT IN ('recorded', 'repeat') OR choice <> 'accept' THEN
                RETURN outcome;
            END IF;
            SELECT expires_at INTO deadline FROM proposals
            WHERE id = pid AND state = 'pending';
            IF NOT FOUND THEN RETURN outcome; END IF;
            SELECT count(*) INTO member_count FROM proposal_members WHERE proposal_id = pid;
            IF (SELECT count(*) FROM votes WHERE proposal_id = pid AND decision = 'accept')
                <> member_count THEN RETURN outcome; END IF;
            PERFORM a.owner FROM assignments a
            JOIN proposal_members m USING (round_id, owner)
            WHERE m.proposal_id = pid ORDER BY a.owner FOR UPDATE OF a;
            IF proposal_expired(clock_timestamp(), deadline) THEN
                UPDATE proposals SET state = 'expired' WHERE id = pid;
                RETURN 'closed';
            END IF;
            -- Every expected owner must still hold the original slot, and every
            -- destination must be supplied by another member of this cycle.
            IF member_count NOT IN (2, 3) OR EXISTS (
                SELECT 1 FROM proposal_members m
                JOIN assignments a USING (round_id, owner)
                WHERE m.proposal_id = pid AND (
                    a.slot <> m.original_slot OR NOT EXISTS (
                        SELECT 1 FROM proposal_members donor
                        WHERE donor.proposal_id = pid AND donor.original_slot = m.offered_slot
                    )
                )
            ) THEN
                UPDATE proposals SET state = 'invalidated' WHERE id = pid;
                RETURN 'invalidated';
            END IF;
            -- The deferrable slot constraint checks the completed statement.
            UPDATE assignments a SET slot = m.offered_slot
            FROM proposal_members m
            WHERE m.proposal_id = pid AND a.round_id = m.round_id AND a.owner = m.owner;
            GET DIAGNOSTICS changed = ROW_COUNT;
            IF changed <> member_count THEN
                RAISE EXCEPTION 'Incomplete slot rotation';
            END IF;
            UPDATE proposals SET state = 'confirmed' WHERE id = pid;
            RETURN outcome;
        END
        $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION cast_vote(uuid, text, text)")
    op.execute("ALTER FUNCTION record_vote(uuid, text, text) RENAME TO cast_vote")
