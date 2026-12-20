"""Remember only the destination calendar identifier. OAuth tokens stay in the browser."""

from alembic import op

revision = "0021_personal_calendars"
down_revision = "0020_templates"


def upgrade() -> None:
    op.execute("CREATE TABLE personal_calendars (subject text PRIMARY KEY, calendar_id text NOT NULL)")


def downgrade() -> None:
    op.drop_table("personal_calendars")
