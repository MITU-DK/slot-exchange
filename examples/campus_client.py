"""Run against a trusted Slot Exchange API base, e.g. https://campus.example/api/v1."""
import hmac
import json
import os
import time
from urllib.parse import urlsplit

import requests


def verify_publication(body: bytes, timestamp: str, signature: str, secret: bytes, organization: str) -> dict:
    """Call before processing. Store event['id'] uniquely with the receiving system's changes."""
    if not timestamp.isascii() or not timestamp.isdecimal() or len(timestamp) > 12:
        raise ValueError("Invalid timestamp")
    if abs(time.time() - int(timestamp)) > 300:
        raise ValueError("Expired delivery")
    expected = hmac.digest(secret, timestamp.encode() + b"." + body, "sha256").hex()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        raise ValueError("Invalid signature")
    event = json.loads(body)
    if event["organization_id"] != organization or event["type"] != "round.published" or event["api_version"] != "v1":
        raise ValueError("Unexpected publication")
    return event


def main():
    base = os.environ["SLOT_API_BASE"].rstrip("/")
    if urlsplit(base).scheme != "https":
        raise SystemExit("Set SLOT_API_BASE to a trusted HTTPS URL ending in /api/v1")
    sample = requests.get(base + "/sandbox", timeout=10)
    sample.raise_for_status()
    result = requests.post(base + "/sandbox/preview", json=sample.json(), timeout=10)
    result.raise_for_status()
    print("Sample participants helped", result.json()["best"]["proposed_people"])
    if key := os.getenv("SLOT_ROUNDS_KEY"):
        response = requests.get(base + "/rounds", headers={"Authorization": "Bearer " + key},
                                allow_redirects=False, timeout=10)
        response.raise_for_status()
        print("Rounds on first page", len(response.json()))


if __name__ == "__main__":
    main()
