"""Store only the slots each participant accepts within a round."""

from alembic import op

revision = "0002_preferences"
down_revision = "0001_roster"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE preferences (
            round_id uuid NOT NULL,
            owner text NOT NULL,
            slot text NOT NULL,
            PRIMARY KEY (round_id, owner, slot),
            FOREIGN KEY (round_id, owner) REFERENCES assignments(round_id, owner),
            FOREIGN KEY (round_id, slot) REFERENCES slots(round_id, slot)
        )
    """)


def downgrade() -> None:
    op.drop_table("preferences")
