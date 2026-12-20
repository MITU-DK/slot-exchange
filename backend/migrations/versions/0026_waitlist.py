"""Retain previous proposals and votes when replacing a declining student."""

from alembic import op

revision = "0026_waitlist"
down_revision = "0025_project_teams"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE waitlist (
            ticket bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            round_id uuid NOT NULL,
            owner text NOT NULL,
            UNIQUE (round_id, owner),
            FOREIGN KEY (round_id, owner) REFERENCES assignments(round_id, owner)
        )
    """)
    op.execute("""
        ALTER TABLE proposals ADD COLUMN replaces uuid UNIQUE,
        ADD FOREIGN KEY (round_id, replaces) REFERENCES proposals(round_id, id)
    """)
    # proposal_owner still uniquely identifies each voter in a given proposal.
    op.execute("ALTER TABLE proposal_members ADD COLUMN archived boolean NOT NULL DEFAULT false")
    for column, constraint in [("owner", "pkey"), ("original_slot", "round_id_original_slot_key"),
                               ("offered_slot", "round_id_offered_slot_key")]:
        op.drop_constraint("proposal_members_" + constraint, "proposal_members")
        op.execute(f"CREATE UNIQUE INDEX current_{column} ON proposal_members(round_id, {column}) WHERE NOT archived")
    # One private notification per kind. Refresh it on repeated declines.
    op.execute("""
        CREATE FUNCTION refresh_outcome() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO round_activity (round_id, owner, kind)
            SELECT round_id, owner, NEW.state FROM proposal_members WHERE proposal_id = NEW.id
            ON CONFLICT (round_id, owner, kind) DO UPDATE
                SET id = excluded.id, occurred_at = excluded.occurred_at, read_at = NULL;
            RETURN NULL;
        END
        $$
    """)
    outcome("refresh_outcome")


def outcome(function: str) -> None:
    op.execute("DROP TRIGGER log_outcome ON proposals")
    op.execute(f"""
        CREATE TRIGGER log_outcome AFTER UPDATE OF state ON proposals
        FOR EACH ROW WHEN (OLD.state = 'pending' AND NEW.state <> 'pending')
        EXECUTE FUNCTION {function}()
    """)


def downgrade() -> None:
    # Reinstating uniqueness fails rather than erasing replacement votes.
    op.create_primary_key("proposal_members_pkey", "proposal_members", ["round_id", "owner"])
    for column in ["original_slot", "offered_slot"]:
        op.create_unique_constraint(f"proposal_members_round_id_{column}_key", "proposal_members", ["round_id", column])
    outcome("log_round_activity")
    op.execute("DROP FUNCTION refresh_outcome()")
    op.drop_column("proposal_members", "archived")
    op.drop_column("proposals", "replaces")
    op.drop_table("waitlist")
