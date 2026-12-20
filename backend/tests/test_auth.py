import time

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.auth import SESSION
from backend.app.main import app


@pytest.mark.anyio
async def test_verified_login_and_logout(client: AsyncClient, monkeypatch, provider) -> None:
    nonce = (await client.get("/auth/session")).json()["nonce"]
    another_tab = await client.get("/auth/session")
    assert another_tab.json()["nonce"] == nonce
    assert "set-cookie" not in another_tab.headers

    async def sign_in(**changes):
        token = provider("A", **({"nonce": nonce} | changes))
        return await client.post(
            "/auth/google", json={"credential": token}, headers={"X-Login-Nonce": nonce}
        )

    assert (await sign_in(aud="another-client")).status_code == 401
    assert (await sign_in(nonce="different")).status_code == 401
    assert (await sign_in(exp=int(time.time()) - 60)).status_code == 401
    assert (await sign_in(iss="another-provider")).status_code == 401
    assert SESSION not in client.cookies
    signed_in = await sign_in()
    assert signed_in.status_code == 204
    assert "HttpOnly" in signed_in.headers["set-cookie"]
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "B")
    assert (await client.get("/auth/session")).json() == {"subject": "A", "can_create": False}
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "B, A")
    assert (await client.get("/auth/session")).json()["can_create"] is True
    assert (await sign_in()).status_code == 403
    assert (await client.delete("/auth/session")).status_code == 204
    assert (await client.get("/rounds/00000000-0000-0000-0000-000000000001/me")).status_code == 401


@pytest.mark.anyio
async def test_independent_sessions_and_organizer_access(client, provider, monkeypatch):
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "club")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as club:
        student_nonce = (await client.get("/auth/session")).json()["nonce"]
        club_nonce = (await club.get("/auth/session")).json()["nonce"]
        assert student_nonce != club_nonce
        token = provider("club", club_nonce)
        login = {"json": {"credential": token}, "headers": {"X-Login-Nonce": club_nonce}}
        assert (await client.post("/auth/google", **login)).status_code == 403
        assert (await club.post("/auth/google", **login)).status_code == 204
        student = await client.post("/auth/google", json={"credential": provider("A", student_nonce)},
                                    headers={"X-Login-Nonce": student_nonce})
        assert student.status_code == 204
        assert (await client.get("/auth/session")).json() == {"subject": "A", "can_create": False}
        assert (await club.get("/auth/session")).json() == {"subject": "club", "can_create": True}
        assert (await client.delete("/auth/session")).status_code == 204
        assert (await client.get("/rounds")).status_code == 401
        assert (await club.get("/auth/session")).json()["subject"] == "club"


@pytest.mark.anyio
@pytest.mark.parametrize(("verified", "domain", "eligible"), [
    (True, "campus.example", True),
    (True, "other.example", False),
    (True, None, False),
    (False, "campus.example", False),
    ("true", "campus.example", False),
])
async def test_workspace_proof_from_signed_google_claims(client, provider, verified, domain, eligible):
    nonce = (await client.get("/auth/session")).json()["nonce"]
    token = provider("student", nonce, email="Student@Campus.Example", email_verified=verified, hd=domain)
    login = await client.post("/auth/google", json={"credential": token}, headers={"X-Login-Nonce": nonce})
    assert login.status_code == 204
    session = (await client.get("/auth/session")).json()
    assert session["subject"] == "student"
    assert session.get("workspace_email") == ("student@campus.example" if eligible else None)
    if not eligible:
        response = await client.post("/invitations/00000000-0000-0000-0000-000000000001/accept")
        assert response.status_code == 403
