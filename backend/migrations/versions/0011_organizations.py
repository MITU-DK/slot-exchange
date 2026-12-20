"""Scope new campus rounds while keeping existing standalone rounds intact."""

from alembic import op

revision = "0011_organizations"
down_revision = "0010_round_context"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE organizations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name varchar(100) NOT NULL CHECK (btrim(name) <> ''),
            created_by text NOT NULL,
            UNIQUE (created_by, name)
        )
    """)
    op.execute("""
        CREATE TABLE organization_members (
            organization_id uuid NOT NULL REFERENCES organizations(id),
            subject text NOT NULL CHECK (btrim(subject) <> ''),
            role text NOT NULL CHECK (role IN ('admin', 'organizer', 'member')),
            PRIMARY KEY (organization_id, subject)
        )
    """)
    op.execute("CREATE INDEX memberships_by_subject ON organization_members (subject, organization_id)")
    op.execute("ALTER TABLE rounds ADD COLUMN organization_id uuid REFERENCES organizations(id)")
    op.execute("""
        CREATE FUNCTION organization_access(org uuid, actor text, managing boolean)
        RETURNS boolean LANGUAGE sql STABLE AS $$
            SELECT org IS NULL OR EXISTS (
                SELECT 1 FROM organization_members m
                WHERE m.organization_id = org AND m.subject = actor
                  AND (NOT managing OR m.role IN ('admin', 'organizer'))
            )
        $$
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM organizations) THEN
                RAISE EXCEPTION 'Restore a pre-organization backup to avoid removing access boundaries';
            END IF;
        END $$
    """)
    op.execute("DROP FUNCTION organization_access(uuid, text, boolean)")
    op.drop_column("rounds", "organization_id")
    op.drop_table("organization_members")
    op.drop_table("organizations")
