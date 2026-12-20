"""Tenant-scoped indicators for work that may need organizer attention."""
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from .history import require_admin
from .preferences import User, database

router = APIRouter(prefix="/organizations")

METRICS = text("""
    WITH owned AS (
        SELECT id, phase, snapshot_version FROM rounds WHERE organization_id=:org
    ), previews AS (
        SELECT j.state, j.run_at FROM preview_jobs j JOIN owned r ON r.id=j.round_id
        WHERE r.phase='open' AND r.snapshot_version=j.version
    )
    SELECT
        (SELECT count(*) FROM previews WHERE state='dead') AS failed_previews,
        (SELECT count(*) FROM previews WHERE state='queued'
            AND run_at < statement_timestamp() - interval '30 seconds') AS late_previews,
        (SELECT count(*) FROM proposals p JOIN owned r ON r.id=p.round_id
            WHERE p.state='pending' AND p.expires_at < statement_timestamp() - interval '30 seconds') AS late_expiries,
        (SELECT count(*) FROM notification_outbox n JOIN round_activity a ON a.id=n.event_id
            JOIN owned r ON r.id=a.round_id WHERE n.delivered_at IS NULL
            AND n.created_at < statement_timestamp() - interval '30 seconds') AS late_notifications
""")


class Health(BaseModel):
    failed_previews: int
    late_previews: int
    late_expiries: int
    late_notifications: int


@router.get("/{org}/health")
def health(org: UUID, owner: User, response: Response) -> Health:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        return Health.model_validate(conn.execute(METRICS, {"org": org}).mappings().one())
