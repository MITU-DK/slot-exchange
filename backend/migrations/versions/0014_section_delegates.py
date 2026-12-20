"""Bind delegated round access to a section and a current membership."""

from alembic import op

revision = "0014_section_delegates"
down_revision = "0013_academic_sections"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE section_delegates (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            section_id uuid NOT NULL,
            subject text NOT NULL,
            role text NOT NULL CHECK (role IN ('faculty', 'coordinator')),
            granted_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            UNIQUE (section_id, subject),
            FOREIGN KEY (organization_id, section_id)
                REFERENCES academic_sections(organization_id, id) ON DELETE CASCADE,
            FOREIGN KEY (organization_id, subject)
                REFERENCES organization_members(organization_id, subject) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX delegate_membership ON section_delegates (organization_id, subject)")
    op.execute("""
        CREATE FUNCTION round_staff(r rounds, actor text) RETURNS text LANGUAGE sql STABLE AS $$
            SELECT CASE WHEN r.organizer = actor AND organization_access(r.organization_id, actor, true)
                THEN 'owner'
                ELSE (SELECT d.role FROM section_delegates d
                      WHERE d.organization_id = r.organization_id AND d.section_id = r.section_id
                        AND d.subject = actor)
            END
        $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION round_staff(rounds, text)")
    op.drop_table("section_delegates")
