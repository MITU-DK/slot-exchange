"""Single-use join links, and seat owners that can be renamed before a round is frozen."""
from alembic import op

revision = "0034_join_links"
down_revision = "0033_roster_import"

SEAT_TABLES = ("preferences", "proposal_members", "round_activity", "market_listings", "waitlist")


def upgrade():
    # A student claims a placeholder seat by renaming its owner, so every reference must follow.
    for table in SEAT_TABLES:
        op.execute(f"""
            ALTER TABLE {table} DROP CONSTRAINT {table}_round_id_owner_fkey,
              ADD CONSTRAINT {table}_round_id_owner_fkey FOREIGN KEY (round_id, owner)
              REFERENCES assignments(round_id, owner) ON UPDATE CASCADE
        """)
    op.execute("""
        ALTER TABLE votes DROP CONSTRAINT votes_proposal_id_owner_fkey,
          ADD CONSTRAINT votes_proposal_id_owner_fkey FOREIGN KEY (proposal_id, owner)
          REFERENCES proposal_members(proposal_id, owner) ON UPDATE CASCADE;
        CREATE TABLE join_links (
            round_id uuid NOT NULL,
            owner text NOT NULL,
            code_hash bytea NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            claimed_at timestamptz,
            PRIMARY KEY (round_id, owner),
            FOREIGN KEY (round_id, owner) REFERENCES assignments(round_id, owner)
                ON UPDATE CASCADE ON DELETE CASCADE
        )
    """)


def downgrade():
    op.execute("DROP TABLE join_links")
    op.execute("""
        ALTER TABLE votes DROP CONSTRAINT votes_proposal_id_owner_fkey,
          ADD CONSTRAINT votes_proposal_id_owner_fkey FOREIGN KEY (proposal_id, owner)
          REFERENCES proposal_members(proposal_id, owner)
    """)
    for table in SEAT_TABLES:
        op.execute(f"""
            ALTER TABLE {table} DROP CONSTRAINT {table}_round_id_owner_fkey,
              ADD CONSTRAINT {table}_round_id_owner_fkey FOREIGN KEY (round_id, owner)
              REFERENCES assignments(round_id, owner)
        """)
