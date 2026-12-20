"""Freeze the selected exchanges and publish one private offer per member."""
from alembic import op

revision = "0003_proposals"
down_revision = "0002_preferences"


def upgrade() -> None:
    op.execute("ALTER TABLE rounds ADD COLUMN frozen_plan jsonb")
    op.execute("""
        CREATE TABLE proposals (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            round_id uuid NOT NULL REFERENCES rounds(id),
            snapshot_version integer NOT NULL,
            cycle_number integer NOT NULL,
            expires_at timestamptz NOT NULL,
            state text NOT NULL DEFAULT 'pending',
            UNIQUE (round_id, snapshot_version, cycle_number),
            UNIQUE (round_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE proposal_members (
            round_id uuid NOT NULL,
            proposal_id uuid NOT NULL,
            owner text NOT NULL,
            original_slot text NOT NULL,
            offered_slot text NOT NULL,
            PRIMARY KEY (round_id, owner),
            UNIQUE (round_id, original_slot),
            UNIQUE (round_id, offered_slot),
            CHECK (original_slot <> offered_slot),
            FOREIGN KEY (round_id, proposal_id) REFERENCES proposals(round_id, id),
            FOREIGN KEY (round_id, owner) REFERENCES assignments(round_id, owner),
            FOREIGN KEY (round_id, original_slot) REFERENCES slots(round_id, slot),
            FOREIGN KEY (round_id, offered_slot) REFERENCES slots(round_id, slot)
        )
    """)


def downgrade() -> None:
    op.drop_table("proposal_members")
    op.drop_table("proposals")
    op.drop_column("rounds", "frozen_plan")
