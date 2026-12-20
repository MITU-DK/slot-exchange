import json
import logging
from uuid import UUID

import pytest


@pytest.mark.anyio
async def test_trace_omits_identity_and_request_data(client, caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error.slot_exchange"):
        denied = await client.get("/rounds/00000000-0000-0000-0000-000000000012/me?token=secret",
                                  headers={"X-Trace-ID": "untrusted", "Cookie": "private=secret"})
        missing = await client.get("/student@example.org")
    assert denied.status_code == 401 and missing.status_code == 404
    assert UUID(denied.headers["X-Trace-ID"]) != UUID(missing.headers["X-Trace-ID"])
    records = [r.message for r in caplog.records if r.name == "uvicorn.error.slot_exchange"]
    assert len(records) == 2
    for raw, response in zip(records, [denied, missing]):
        record = json.loads(raw)
        assert record["trace_id"] == response.headers["X-Trace-ID"]
        assert record["status"] == response.status_code
        assert record["elapsed_ms"] >= 0
        assert all(value not in raw for value in ["secret", "untrusted", "student@", "000000000012"])
