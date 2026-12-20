"""Invalidate authorized views after commit. No preference or vote data in payloads."""
from alembic import op

revision = "0031_live_events"
down_revision = "0030_integrations"

TABLES = {
    "rounds": "id", "preferences": "round_id", "assignments": "round_id",
    "proposals": "round_id", "proposal_members": "round_id", "votes": "vote",
    "waitlist": "round_id", "faculty_reviews": "round_id", "preview_jobs": "round_id",
    "market_offers": "market", "market_listings": "round_id",
    "inbox_versions": "inbox", "section_delegates": "access", "organization_members": "access",
}


def upgrade():
    op.execute("""
        CREATE FUNCTION signal_live_view() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            item jsonb := CASE WHEN TG_OP='DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
            topic text;
            actor text;
        BEGIN
            CASE TG_ARGV[0]
                WHEN 'vote' THEN
                    SELECT round_id::text INTO topic FROM proposals WHERE id=(item->>'proposal_id')::uuid;
                WHEN 'market' THEN
                    SELECT round_id::text INTO topic FROM market_listings WHERE id=(item->>'first_id')::uuid;
                WHEN 'inbox' THEN
                    topic := 'inbox-' || encode(sha256(convert_to(item->>'recipient','UTF8')), 'hex');
                WHEN 'access' THEN topic := 'access';
                ELSE topic := item->>TG_ARGV[0];
            END CASE;
            -- Avoid waking every student on every individual vote or edit.
            IF TG_TABLE_NAME IN ('votes', 'proposals') THEN
                FOR actor IN SELECT owner FROM proposal_members
                    WHERE proposal_id=coalesce(item->>'proposal_id', item->>'id')::uuid
                LOOP
                    PERFORM pg_notify('slot_changes', 'person-' || encode(sha256(convert_to(actor,'UTF8')), 'hex'));
                END LOOP;
                IF TG_TABLE_NAME='proposals' THEN
                    PERFORM pg_notify('slot_changes', 'waiting-' || topic);
                END IF;
                topic := 'status-' || topic;
            ELSIF TG_TABLE_NAME IN ('assignments', 'preferences', 'waitlist', 'proposal_members') THEN
                PERFORM pg_notify('slot_changes', 'person-' || encode(sha256(convert_to(item->>'owner','UTF8')), 'hex'));
                topic := 'status-' || topic;
            END IF;
            IF topic IS NOT NULL THEN
                PERFORM pg_notify('slot_changes', topic);
            END IF;
            RETURN NULL;
        END $$;
    """)
    for table, key in TABLES.items():
        op.execute(f"""
            CREATE TRIGGER signal_view AFTER INSERT OR UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION signal_live_view('{key}')
        """)


def downgrade():
    for table in TABLES:
        op.execute(f"DROP TRIGGER signal_view ON {table}")
    op.execute("DROP FUNCTION signal_live_view()")
