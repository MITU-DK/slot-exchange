"""Create rounds and their initial slot ownership."""

from alembic import op

revision = "0001_roster"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE rounds (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            organizer text NOT NULL CHECK (organizer ~ '[^[:space:]]'),
            time_zone text NOT NULL CHECK (time_zone ~ '[^[:space:]]'),
            request_cutoff timestamptz NOT NULL,
            proposal_expiry timestamptz NOT NULL,
            phase text NOT NULL DEFAULT 'open' CHECK (phase IN ('open', 'frozen', 'published')),
            snapshot_version integer NOT NULL DEFAULT 0 CHECK (snapshot_version >= 0),
            CHECK (request_cutoff < proposal_expiry)
        )
    """)
    op.execute("""
        CREATE TABLE slots (
            round_id uuid NOT NULL REFERENCES rounds(id),
            slot text NOT NULL CHECK (slot ~ '[^[:space:]]'),
            PRIMARY KEY (round_id, slot)
        )
    """)
    op.execute("""
        CREATE TABLE assignments (
            round_id uuid NOT NULL,
            owner text NOT NULL CHECK (owner ~ '[^[:space:]]'),
            slot text NOT NULL,
            PRIMARY KEY (round_id, owner),
            FOREIGN KEY (round_id, slot) REFERENCES slots(round_id, slot),
            CONSTRAINT one_owner_per_slot UNIQUE (round_id, slot)
                DEFERRABLE INITIALLY IMMEDIATE
        )
    """)


def downgrade() -> None:
    op.drop_table("assignments")
    op.drop_table("slots")
    op.drop_table("rounds")
