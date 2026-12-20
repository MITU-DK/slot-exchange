from typing import Literal

from fastapi import HTTPException
from sqlalchemy import Engine, text

WINDOW = 10
LIMIT = 20
CONSUME = text("""
    INSERT INTO write_budgets AS b (actor, operation, resets_at, hits)
    VALUES (:actor, :operation, statement_timestamp() + :seconds * interval '1 second', 1)
    ON CONFLICT (actor, operation) DO UPDATE SET
        hits = CASE WHEN b.resets_at <= statement_timestamp() THEN 1 ELSE b.hits + 1 END,
        resets_at = CASE WHEN b.resets_at <= statement_timestamp() THEN excluded.resets_at ELSE b.resets_at END
    WHERE b.hits < :budget OR b.resets_at <= statement_timestamp()
    RETURNING 1
""")


def consume(engine: Engine, actor: str, operation: Literal["preferences", "vote"]) -> None:
    # Count rejected business operations too. Release the budget row before
    # locking a proposal or round, and never share a budget by campus IP.
    with engine.begin() as conn:
        accepted = conn.scalar(CONSUME, {"actor": actor, "operation": operation,
                                         "seconds": WINDOW, "budget": LIMIT})
    if accepted is None:
        raise HTTPException(429, f"Too many requests. Try again in {WINDOW} seconds.",
                            headers={"Retry-After": str(WINDOW)})
