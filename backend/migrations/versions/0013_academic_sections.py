"""Keep an academic section and its rounds inside the same organization."""

from alembic import op

revision = "0013_academic_sections"
down_revision = "0012_invitations"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE academic_sections (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL REFERENCES organizations(id),
            department varchar(80) NOT NULL CHECK (btrim(department) <> ''),
            semester varchar(40) NOT NULL CHECK (btrim(semester) <> ''),
            course varchar(100) NOT NULL CHECK (btrim(course) <> ''),
            section varchar(40) NOT NULL CHECK (btrim(section) <> ''),
            UNIQUE (organization_id, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX section_identity ON academic_sections
            (organization_id, lower(department), lower(semester), lower(course), lower(section))
    """)
    op.execute("""
        CREATE FUNCTION academic_details(section_key uuid) RETURNS json LANGUAGE sql STABLE STRICT AS $$
            SELECT row_to_json(details) FROM (
                SELECT id, department, semester, course, section
                FROM academic_sections WHERE id = section_key
            ) details
        $$
    """)
    op.execute("""
        ALTER TABLE rounds ADD COLUMN section_id uuid,
            ADD CONSTRAINT section_requires_org CHECK (section_id IS NULL OR organization_id IS NOT NULL),
            ADD FOREIGN KEY (organization_id, section_id) REFERENCES academic_sections(organization_id, id)
    """)


def downgrade() -> None:
    op.drop_column("rounds", "section_id")
    op.execute("DROP FUNCTION academic_details(uuid)")
    op.drop_table("academic_sections")
