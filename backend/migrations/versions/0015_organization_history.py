"""Record organization administration and configure new invitation lifetimes."""

from alembic import op

revision = "0015_organization_history"
down_revision = "0014_section_delegates"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE organizations ADD COLUMN invitation_days smallint NOT NULL DEFAULT 7
            CHECK (invitation_days BETWEEN 1 AND 30)
    """)
    op.execute("""
        CREATE TABLE organization_history (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES organizations(id),
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            actor text NOT NULL,
            action text NOT NULL,
            target text NOT NULL,
            section_id uuid,
            FOREIGN KEY (organization_id, section_id) REFERENCES academic_sections(organization_id, id)
        )
    """)
    op.execute("CREATE INDEX history_by_org ON organization_history (organization_id, id DESC)")


def downgrade() -> None:
    op.drop_table("organization_history")
    op.drop_column("organizations", "invitation_days")
