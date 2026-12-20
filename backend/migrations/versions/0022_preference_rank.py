"""Existing choices have no priority until a participant explicitly ranks them."""

from alembic import op

revision = "0022_preference_rank"
down_revision = "0021_personal_calendars"


def upgrade() -> None:
    op.execute("ALTER TABLE preferences ADD COLUMN priority smallint CHECK (priority > 0)")


def downgrade() -> None:
    op.drop_column("preferences", "priority")
