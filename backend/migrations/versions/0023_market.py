"""A preference edit or withdrawal retires the opaque listing and its offers."""

from alembic import op

revision = "0023_market"
down_revision = "0022_preference_rank"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE market_listings (
            round_id uuid NOT NULL, owner text NOT NULL,
            id uuid UNIQUE NOT NULL DEFAULT gen_random_uuid(),
            PRIMARY KEY (round_id, owner),
            FOREIGN KEY (round_id, owner) REFERENCES assignments(round_id, owner)
        )
    """)
    op.execute("""
        CREATE TABLE market_offers (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            first_id uuid NOT NULL REFERENCES market_listings(id) ON DELETE CASCADE,
            second_id uuid NOT NULL REFERENCES market_listings(id) ON DELETE CASCADE,
            third_id uuid REFERENCES market_listings(id) ON DELETE CASCADE,
            approved uuid[] NOT NULL
        )
    """)
    op.execute("""
        CREATE FUNCTION retire_listing() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM market_listings WHERE round_id = OLD.round_id AND owner = OLD.owner;
            RETURN OLD;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER retire_listing AFTER DELETE ON preferences
        FOR EACH ROW EXECUTE FUNCTION retire_listing()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER retire_listing ON preferences")
    op.execute("DROP FUNCTION retire_listing()")
    op.drop_table("market_offers")
    op.drop_table("market_listings")
