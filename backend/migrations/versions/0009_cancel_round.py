"""Allow cancellation before publication without deleting the roster."""

from alembic import op

revision = "0009_cancel_round"
down_revision = "0008_activity"


def update_constraints(include_cancelled: bool) -> None:
    phases = "'open', 'frozen', 'published'"
    events = "'assigned', 'offered', 'unmatched', 'confirmed', 'declined', 'expired', 'invalidated'"
    if include_cancelled:
        phases += ", 'cancelled'"
        events += ", 'cancelled'"
    op.drop_constraint("rounds_phase_check", "rounds", type_="check")
    op.create_check_constraint("rounds_phase_check", "rounds", f"phase IN ({phases})")
    op.drop_constraint("round_activity_kind_check", "round_activity", type_="check")
    op.create_check_constraint("round_activity_kind_check", "round_activity", f"kind IN ({events})")


def upgrade() -> None:
    update_constraints(True)


def downgrade() -> None:
    # Fail validation if reverting would require reopening cancelled rounds.
    update_constraints(False)
