"""Keep a project team on one session through a whole-group rotation."""

from alembic import op

revision = "0025_project_teams"
down_revision = "0024_exchange_conditions"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE assignments ADD COLUMN team varchar(80)
            CHECK (team IS NULL OR btrim(team) <> '')
    """)
    op.execute("""
        CREATE FUNCTION valid_group(pid uuid, n integer) RETURNS boolean LANGUAGE sql STABLE AS $$
            WITH moves AS (
                SELECT a.team, a.round_id, a.owner, s.session_name AS destination,
                       original.session_name AS source, donor.team AS donor_team
                FROM proposal_members m JOIN assignments a USING (round_id, owner)
                JOIN slots s ON s.round_id = a.round_id AND s.slot = m.offered_slot
                JOIN slots original ON original.round_id = a.round_id AND original.slot = a.slot
                JOIN assignments donor ON donor.round_id = a.round_id AND donor.slot = m.offered_slot
                WHERE m.proposal_id = pid
            ), groups AS (
                SELECT team, round_id, count(*) AS included, count(DISTINCT destination) AS destinations,
                       count(DISTINCT donor_team) AS donors, count(DISTINCT source) AS sources,
                       bool_and(source <> destination AND team <> donor_team) AS moving
                FROM moves GROUP BY team, round_id
            )
            SELECT CASE WHEN NOT EXISTS (SELECT FROM moves WHERE team IS NOT NULL)
                THEN n IN (2, 3)
                ELSE (SELECT count(*) FROM groups) IN (2, 3)
                    AND (SELECT min(included) = max(included) FROM groups)
                    AND NOT EXISTS (
                        SELECT FROM groups g WHERE team IS NULL OR destinations <> 1 OR donors <> 1
                        OR sources <> 1 OR moving IS NOT TRUE OR included <> (
                            SELECT count(*) FROM assignments a
                            WHERE a.round_id = g.round_id AND a.team = g.team
                        )
                    )
            END
        $$
    """)
    op.execute("ALTER FUNCTION cast_vote(uuid, text, text) RENAME TO cast_vote_before_teams")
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
            IF NOT valid_group(pid, member_count) OR EXISTS (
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
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM assignments WHERE team IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot remove team boundaries from an existing roster';
            END IF;
        END $$
    """)
    op.execute("DROP FUNCTION cast_vote(uuid, text, text)")
    op.execute("ALTER FUNCTION cast_vote_before_teams(uuid, text, text) RENAME TO cast_vote")
    op.execute("DROP FUNCTION valid_group(uuid, integer)")
    op.drop_column("assignments", "team")
