"""Store the first effective date on the slot and additional weekly meetings separately."""

from alembic import op

revision = "0019_lab_meetings"
down_revision = "0018_session_seats"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE lab_meetings (
            round_id uuid NOT NULL,
            slot text NOT NULL,
            starts_at timestamptz NOT NULL,
            ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
            PRIMARY KEY (round_id, slot, starts_at),
            FOREIGN KEY (round_id, slot) REFERENCES slots(round_id, slot) ON DELETE CASCADE
        )
    """)
    op.execute("""
        CREATE VIEW scheduled_meetings AS
            SELECT round_id, slot, starts_at, ends_at FROM slots WHERE starts_at IS NOT NULL
            UNION ALL SELECT round_id, slot, starts_at, ends_at FROM lab_meetings
    """)
    op.execute("""
        CREATE FUNCTION extra_meetings(rid uuid, label text) RETURNS json LANGUAGE sql STABLE STRICT AS $$
            SELECT json_agg(json_build_object('starts_at', starts_at, 'ends_at', ends_at) ORDER BY starts_at)
            FROM lab_meetings WHERE round_id = rid AND slot = label
        $$
    """)
    op.execute("ALTER FUNCTION slot_conflicts(uuid, text, text) RENAME TO single_slot_conflicts")
    op.execute("""
        CREATE FUNCTION slot_conflicts(rid uuid, actor text, target text)
        RETURNS boolean LANGUAGE sql STABLE AS $$
            SELECT EXISTS (
                SELECT 1 FROM scheduled_meetings candidate
                JOIN assignments held ON held.owner = actor AND held.round_id <> rid
                JOIN scheduled_meetings booked ON booked.round_id = held.round_id AND booked.slot = held.slot
                JOIN rounds r ON r.id = held.round_id
                WHERE candidate.round_id = rid AND candidate.slot = target
                  AND r.phase <> 'cancelled' AND organization_access(r.organization_id, actor, false)
                  AND candidate.starts_at < booked.ends_at AND booked.starts_at < candidate.ends_at
            )
        $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION slot_conflicts(uuid, text, text)")
    op.execute("ALTER FUNCTION single_slot_conflicts(uuid, text, text) RENAME TO slot_conflicts")
    op.execute("DROP FUNCTION extra_meetings(uuid, text)")
    op.execute("DROP VIEW scheduled_meetings")
    op.drop_table("lab_meetings")
