"""Read-only integrations and opt-in publication events."""
from alembic import op

revision = "0030_integrations"
down_revision = "0029_write_budgets"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE integration_keys (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL REFERENCES organizations(id),
            issued_by text NOT NULL,
            label varchar(60) NOT NULL,
            scope text NOT NULL CHECK (scope IN ('rounds:read','reports:read')),
            digest bytea NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz
        )
    """)
    op.execute("CREATE INDEX integration_org ON integration_keys(organization_id, created_at DESC)")
    op.execute("ALTER TABLE organizations ADD COLUMN webhook_enabled boolean NOT NULL DEFAULT false")
    op.execute("""
        CREATE TABLE publication_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL REFERENCES organizations(id),
            round_id uuid NOT NULL UNIQUE REFERENCES rounds(id),
            version integer NOT NULL,
            attempts integer NOT NULL DEFAULT 0,
            due_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','sent','failed','cancelled'))
        )
    """)
    op.execute("CREATE INDEX webhook_due ON publication_events(organization_id,due_at) WHERE state='queued'")
    op.execute("""
        CREATE FUNCTION queue_publication() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO publication_events(organization_id, round_id, version)
            SELECT id, NEW.id, NEW.snapshot_version FROM organizations
            WHERE id=NEW.organization_id AND webhook_enabled FOR SHARE;
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER send_publication AFTER UPDATE OF phase ON rounds
        FOR EACH ROW WHEN (NEW.phase='published' AND OLD.phase <> 'published')
        EXECUTE FUNCTION queue_publication()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM integration_keys) OR EXISTS (SELECT FROM publication_events)
                OR EXISTS (SELECT FROM organizations WHERE webhook_enabled) THEN
                RAISE EXCEPTION 'Restore a pre-integration backup to preserve integration history';
            END IF;
        END $$
    """)
    op.execute("DROP TRIGGER send_publication ON rounds")
    op.execute("DROP FUNCTION queue_publication()")
    op.drop_table("publication_events")
    op.drop_column("organizations", "webhook_enabled")
    op.drop_table("integration_keys")
