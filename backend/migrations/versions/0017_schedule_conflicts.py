"""Serialize final rotations across rounds sharing participants."""

from alembic import op

revision = "0017_schedule_conflicts"
down_revision = "0016_slot_times"


def upgrade() -> None:
    op.execute("CREATE INDEX assignment_calendar ON assignments (owner, round_id)")
    op.execute("""
        CREATE FUNCTION slot_conflicts(rid uuid, actor text, target text)
        RETURNS boolean LANGUAGE sql STABLE AS $$
            SELECT EXISTS (
                SELECT 1 FROM slots candidate
                JOIN assignments held ON held.owner = actor AND held.round_id <> rid
                JOIN slots booked ON booked.round_id = held.round_id AND booked.slot = held.slot
                JOIN rounds r ON r.id = held.round_id
                WHERE candidate.round_id = rid AND candidate.slot = target
                  AND r.phase <> 'cancelled' AND organization_access(r.organization_id, actor, false)
                  AND candidate.starts_at < booked.ends_at AND booked.starts_at < candidate.ends_at
            )
        $$
    """)
    op.execute("""
        CREATE FUNCTION lock_calendars(actors text[]) RETURNS void LANGUAGE plpgsql AS $$
        DECLARE lock_key bigint;
        BEGIN
            FOR lock_key IN
                SELECT DISTINCT hashtextextended(subject, 17) FROM unnest(actors) AS t(subject) ORDER BY 1
            LOOP
                PERFORM pg_advisory_xact_lock(lock_key);
            END LOOP;
        END
        $$
    """)
    op.execute("ALTER FUNCTION cast_vote(uuid, text, text) RENAME TO cast_vote_before_calendar")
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
            -- The same person can have unrelated proposals in different rounds.
            -- Lock shared calendars first, then read a fresh READ COMMITTED snapshot.
            PERFORM lock_calendars(ARRAY(
                SELECT owner FROM proposal_members WHERE proposal_id = pid
            ));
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
            IF EXISTS (
                SELECT 1 FROM proposal_members m WHERE m.proposal_id = pid
                  AND slot_conflicts(m.round_id, m.owner, m.offered_slot)
            ) THEN
                UPDATE proposals SET state = 'invalidated' WHERE id = pid;
                RETURN 'schedule_conflict';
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
    op.execute("ALTER FUNCTION cast_vote_before_calendar(uuid, text, text) RENAME TO cast_vote")
    op.execute("DROP FUNCTION lock_calendars(text[])")
    op.execute("DROP FUNCTION slot_conflicts(uuid, text, text)")
    op.drop_index("assignment_calendar", table_name="assignments")
