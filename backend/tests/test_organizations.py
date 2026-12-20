from uuid import UUID

import pytest

from backend.app.auth import current_user
from backend.app.live import STATUS
from backend.app.main import app
from backend.app.preferences import MY_ROUNDS, PERSONAL
from backend.app.publication import LOCK

ORG = UUID(int=17)
RID = UUID(int=42)


@pytest.mark.anyio
async def test_organization_admin_boundaries(client, monkeypatch):
    assert (await client.get("/organizations")).status_code == 401
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "club")
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "A")
    result = await client.post("/organizations", json={"name": "Study club"})
    assert result.status_code == 403
    for invalid in ({"name": " "}, {"name": "Club", "created_by": "club"}):
        assert (await client.post("/organizations", json=invalid)).status_code == 422
    path = f"/organizations/{ORG}/members"
    assert (await client.post(path, json={"subject": "A", "role": "admin"})).status_code == 422


def test_existing_assignment_does_not_override_revoked_membership(round_db):
    def query(statement, owner):
        params = {"owner": owner}
        if statement is not MY_ROUNDS:
            params["rid"] = RID
        return round_db(str(statement.bindparams(**params).compile(
            compile_kwargs={"literal_binds": True}
        )) + ";")

    round_db(f"""
        INSERT INTO organizations (id, name, created_by) VALUES ('{ORG}', 'North', 'club');
        INSERT INTO organization_members VALUES ('{ORG}', 'club', 'organizer'), ('{ORG}', 'A', 'member');
        UPDATE rounds SET organization_id = '{ORG}';
    """)
    assert 'slot = "S1"' in query(PERSONAL, "A")
    assert 'organization_name = "North"' in query(MY_ROUNDS, "A")
    assert 'phase = "open"' in query(LOCK, "club")
    assert 'phase = "open"' in query(STATUS, "club")
    round_db(f"""
        DELETE FROM organization_members WHERE subject = 'A';
        UPDATE organization_members SET role = 'member' WHERE subject = 'club';
    """)
    assert 'slot = "' not in query(PERSONAL, "A")
    assert 'organization_name = "' not in query(MY_ROUNDS, "A")
    assert 'phase = "' not in query(LOCK, "club")
    assert 'phase = "' not in query(STATUS, "club")
    assert 'organization_name = "' not in query(MY_ROUNDS, "club")


def test_rejoining_does_not_restore_a_section_grant(round_db):
    section = UUID(int=18)
    round_db(f"""
        INSERT INTO organizations (id, name, created_by) VALUES ('{ORG}', 'North', 'club');
        INSERT INTO organization_members VALUES ('{ORG}', 'club', 'admin'), ('{ORG}', 'A', 'member');
        INSERT INTO academic_sections VALUES ('{section}', '{ORG}', 'CS', 'IV', 'OS', 'A');
        UPDATE rounds SET organization_id = '{ORG}', section_id = '{section}';
        INSERT INTO section_delegates (organization_id, section_id, subject, role, granted_by)
            VALUES ('{ORG}', '{section}', 'A', 'coordinator', 'club');
    """)
    access = "SELECT round_staff(r, 'A') AS staff FROM rounds r;"
    assert 'staff = "coordinator"' in round_db(access)
    round_db(f"""
        DELETE FROM organization_members WHERE subject = 'A';
        INSERT INTO organization_members VALUES ('{ORG}', 'A', 'member');
    """)
    assert 'staff = "coordinator"' not in round_db(access)
    assert 'staff = "owner"' in round_db("SELECT round_staff(r, 'club') AS staff FROM rounds r;")
