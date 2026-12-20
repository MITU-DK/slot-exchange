"""Share short write windows across API instances."""
from alembic import op

revision = "0029_write_budgets"
down_revision = "0028_notification_outbox"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE write_budgets (
            actor text NOT NULL,
            operation text NOT NULL CHECK (operation IN ('preferences','vote')),
            resets_at timestamptz NOT NULL,
            hits integer NOT NULL CHECK (hits > 0),
            PRIMARY KEY (actor, operation)
        )
    """)


def downgrade() -> None:
    op.drop_table("write_budgets")
