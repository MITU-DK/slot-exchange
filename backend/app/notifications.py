"""Deliver refresh signals. The authorized activity query remains the source of content."""

from sqlalchemy import Connection, text

from .preferences import database

DELIVER = text("""
    WITH batch AS (
        SELECT seq FROM notification_outbox WHERE delivered_at IS NULL
        ORDER BY seq LIMIT 100 FOR UPDATE SKIP LOCKED
    ), delivered AS (
        UPDATE notification_outbox n SET delivered_at=clock_timestamp()
        FROM batch b WHERE n.seq=b.seq RETURNING n.recipient
    ), revisions AS (
        INSERT INTO inbox_versions(recipient, revision)
        SELECT recipient, count(*) FROM delivered GROUP BY recipient ORDER BY recipient
        ON CONFLICT (recipient) DO UPDATE SET revision=inbox_versions.revision + excluded.revision
    )
    SELECT count(*) FROM delivered
""")


def deliver(conn: Connection) -> int:
    # The version increment and delivery receipt roll back together on disconnect.
    return conn.scalar(DELIVER)


def inbox_version(owner: str) -> int:
    with database().connect() as conn:
        return conn.scalar(text("SELECT revision FROM inbox_versions WHERE recipient=:owner"),
                           {"owner": owner}) or 0
