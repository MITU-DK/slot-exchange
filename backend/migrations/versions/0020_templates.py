"""Allow organizers to bookmark round settings for reuse."""

from alembic import op

revision = "0020_templates"
down_revision = "0019_lab_meetings"


def upgrade() -> None:
    op.execute("ALTER TABLE rounds ADD COLUMN template boolean NOT NULL DEFAULT false")
    op.execute("CREATE INDEX my_templates ON rounds (organizer, organization_id) WHERE template")


def downgrade() -> None:
    op.drop_column("rounds", "template")
