"""Give existing and new interview rounds a readable name."""

from alembic import op

revision = "0007_round_title"
down_revision = "0006_expiry"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE rounds ADD COLUMN title varchar(100) NOT NULL
        DEFAULT 'Mock interviews' CHECK (title ~ '[^[:space:]]')
    """)


def downgrade() -> None:
    op.drop_column("rounds", "title")
