"""Record one immutable response per proposal member."""

from alembic import op

revision = "0004_votes"
down_revision = "0003_proposals"


def upgrade() -> None:
    op.create_unique_constraint("proposal_owner", "proposal_members", ["proposal_id", "owner"])
    op.execute("""
        CREATE TABLE votes (
            proposal_id uuid NOT NULL,
            owner text NOT NULL,
            decision text NOT NULL CHECK (decision IN ('accept', 'decline')),
            voted_at timestamptz NOT NULL,
            PRIMARY KEY (proposal_id, owner),
            FOREIGN KEY (proposal_id, owner) REFERENCES proposal_members(proposal_id, owner)
        )
    """)
    op.execute("""
        CREATE FUNCTION proposal_expired(checked_at timestamptz, deadline timestamptz)
        RETURNS boolean LANGUAGE sql IMMUTABLE STRICT AS 'SELECT $1 >= $2'
    """)
    op.execute("""
        CREATE FUNCTION cast_vote(pid uuid, actor text, choice text) RETURNS text
        LANGUAGE plpgsql AS $$
        DECLARE
            proposal proposals;
            checked_at timestamptz;
            previous text;
        BEGIN
            SELECT p.* INTO proposal FROM proposals p
            JOIN proposal_members m ON m.proposal_id = p.id
            WHERE p.id = pid AND m.owner = actor FOR UPDATE OF p;
            IF NOT FOUND THEN RETURN 'forbidden'; END IF;
            checked_at := clock_timestamp();
            IF proposal.state = 'pending' AND proposal_expired(checked_at, proposal.expires_at) THEN
                UPDATE proposals SET state = 'expired' WHERE id = pid;
                proposal.state := 'expired';
            END IF;
            SELECT decision INTO previous FROM votes WHERE proposal_id = pid AND owner = actor;
            IF FOUND THEN
                IF previous = choice THEN RETURN 'repeat'; END IF;
                RETURN 'conflict';
            END IF;
            IF proposal.state <> 'pending' THEN RETURN 'closed'; END IF;
            INSERT INTO votes VALUES (pid, actor, choice, checked_at);
            IF choice = 'decline' THEN
                UPDATE proposals SET state = 'declined' WHERE id = pid;
            END IF;
            RETURN 'recorded';
        END
        $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION cast_vote(uuid, text, text)")
    op.execute("DROP FUNCTION proposal_expired(timestamptz, timestamptz)")
    op.drop_table("votes")
    op.drop_constraint("proposal_owner", "proposal_members", type_="unique")
