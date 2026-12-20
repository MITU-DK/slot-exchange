"""Smoke-test an isolated demo origin with synthetic records only."""
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

origin = sys.argv[1].rstrip("/")


def check(path, expected, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(origin + path, data=data, headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=20)
    except HTTPError as error:
        response = error
    with response:
        if response.status != expected:
            raise RuntimeError(f"{path} returned {response.status}, expected {expected}")
        return response.read()


sample = json.loads((Path(__file__).resolve().parents[2] / "examples/round.json").read_text())
assert json.loads(check("/health", 200))["mode"] == "sample"
for route in ("/", "/demo", "/demo/participant"):
    assert b'id="root"' in check(route, 200)
for route in ("/api/auth/session", "/api/rounds", "/account", "/openapi.json"):
    check(route, 404)
result = json.loads(check("/preview", 200, sample))
assert result["pairs_first"]["proposed_people"] == 2 and result["best"]["proposed_people"] == 6
sample["participants"][0]["owner"] = "outside"
check("/preview", 422, sample)
check("/preview", 413, {"oversize": "x" * 4096})
print("Sample matching, public pages, private route isolation and input limits passed")
