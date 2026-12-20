"""Send publication metadata to one operator-configured HTTPS receiver per worker."""
import hmac
import json
import os
import time
from urllib.parse import urlsplit
from uuid import UUID

import requests
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, StrictBool
from sqlalchemy import Engine, text

from .history import record, require_admin
from .preferences import User, database

router = APIRouter(prefix="/organizations")
MAX_ATTEMPTS = 4


class DeliveryStatus(BaseModel):
    configured: bool
    enabled: bool
    queued: int
    failed: int


class Setting(BaseModel):
    enabled: StrictBool


@router.get("/{org}/webhook")
def status(org: UUID, owner: User, response: Response) -> DeliveryStatus:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        row = conn.execute(text("""
            SELECT o.webhook_enabled AS enabled, count(*) FILTER (WHERE e.state='queued') AS queued,
                   count(*) FILTER (WHERE e.state='failed') AS failed
            FROM organizations o LEFT JOIN publication_events e ON e.organization_id=o.id
            WHERE o.id=:org GROUP BY o.id
        """), {"org": org}).mappings().one()
        return DeliveryStatus(configured=os.getenv("WEBHOOK_ORG") == str(org), **row)


@router.put("/{org}/webhook", status_code=204)
def configure(org: UUID, body: Setting, owner: User) -> None:
    with database().begin() as conn:
        require_admin(conn, org, owner)
        if body.enabled and os.getenv("WEBHOOK_ORG") != str(org):
            raise HTTPException(409, "No receiver configured for this organization")
        changed = conn.scalar(text("""
            UPDATE organizations SET webhook_enabled=:enabled
            WHERE id=:org AND webhook_enabled<>:enabled RETURNING id
        """), {"org": org, "enabled": body.enabled})
        if changed:
            if not body.enabled:
                conn.execute(text("""
                    UPDATE publication_events SET state='cancelled'
                    WHERE organization_id=:org AND state='queued'
                """), {"org": org})
            record(conn, org, owner, "Enabled webhook" if body.enabled else "Disabled webhook", "round.published")


def deliver(engine: Engine, org: UUID, url: str, secret: bytes, session: requests.Session) -> bool:
    # A worker crash leaves a lease. Only the latest attempt may finish the event.
    with engine.begin() as conn:
        event = conn.execute(text("""
            WITH picked AS (
                SELECT id FROM publication_events
                WHERE organization_id=:org AND state='queued' AND due_at<=clock_timestamp()
                ORDER BY due_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE publication_events e SET due_at=clock_timestamp()+interval '60 seconds',
                state=CASE WHEN attempts>=:maximum THEN 'failed' ELSE 'queued' END,
                attempts=attempts+1
            FROM picked WHERE e.id=picked.id
            RETURNING e.id, e.round_id, e.version, e.attempts, e.state
        """), {"org": org, "maximum": MAX_ATTEMPTS}).mappings().one_or_none()
    if event is None:
        return False
    if event["state"] == "failed":
        return True
    body = json.dumps({"id": str(event["id"]), "type": "round.published", "api_version": "v1",
                       "organization_id": str(org), "round_id": str(event["round_id"]),
                       "version": event["version"]}, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    signature = hmac.digest(secret, stamp.encode() + b"." + body, "sha256").hex()
    headers = {"Content-Type": "application/json", "X-Slot-Time": stamp, "X-Slot-Signature": signature}
    try:
        with session.post(url, data=body, headers=headers, timeout=(3, 5), stream=True,
                          allow_redirects=False) as result:
            success = 200 <= result.status_code < 300
    except requests.RequestException:
        success = False
    state = "sent" if success else "failed" if event["attempts"] >= MAX_ATTEMPTS else "queued"
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE publication_events SET state=:state,
                due_at=clock_timestamp()+interval '10 seconds' * (1 << (attempts-1))
            WHERE id=:id AND attempts=:attempt AND state='queued'
        """), {"state": state, "id": event["id"], "attempt": event["attempts"]})
    return True


def main() -> None:
    org = UUID(os.environ["WEBHOOK_ORG"])
    url = os.environ["WEBHOOK_URL"]
    parsed = urlsplit(url)
    secret = os.environ["WEBHOOK_SECRET"].encode()
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.fragment or parsed.query or len(secret) < 32):
        raise SystemExit("Configure an HTTPS receiver without credentials, query or fragment and a 32+ byte secret")
    with requests.Session() as session:
        session.trust_env = False
        while True:
            if not deliver(database(), org, url, secret, session):
                time.sleep(3)


if __name__ == "__main__":
    main()
