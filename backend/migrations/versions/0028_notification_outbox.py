"""Persist private inbox updates with the activity that caused them."""
from alembic import op

revision = "0028_notification_outbox"
down_revision = "0027_preview_jobs"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE notification_outbox (
            seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id uuid NOT NULL,
            acknowledged boolean NOT NULL,
            recipient text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            delivered_at timestamptz,
            UNIQUE (event_id, acknowledged)
        )
    """)
    op.execute("CREATE INDEX notification_due ON notification_outbox(seq) WHERE delivered_at IS NULL")
    op.execute("""
        CREATE TABLE inbox_versions (
            recipient text PRIMARY KEY,
            revision bigint NOT NULL
        )
    """)
    op.execute("""
        CREATE FUNCTION queue_notification() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO notification_outbox(event_id, acknowledged, recipient)
            VALUES (NEW.id, NEW.read_at IS NOT NULL, NEW.owner)
            ON CONFLICT (event_id, acknowledged) DO NOTHING;
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER queue_activity AFTER INSERT OR UPDATE OF id, read_at ON round_activity
        FOR EACH ROW EXECUTE FUNCTION queue_notification()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER queue_activity ON round_activity")
    op.execute("DROP FUNCTION queue_notification()")
    op.drop_table("inbox_versions")
    op.drop_table("notification_outbox")
