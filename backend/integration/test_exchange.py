"""Exercise the real HTTP handlers and PostgreSQL with four independent cookie jars."""

import os
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.main import app


@pytest.mark.anyio
async def test_three_way_exchange(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        async def login(owner):
            api = await stack.enter_async_context(
                AsyncClient(transport=ASGITransport(app=app), base_url="https://test")
            )
            nonce = (await api.get("/auth/session")).json()["nonce"]
            result = await api.post("/auth/google", json={"credential": provider(owner, nonce)},
                                    headers={"X-Login-Nonce": nonce})
            assert result.status_code == 204
            return api

        club = await login("club")
        students = [await login(name) for name in "ABC"]
        now = datetime.now(timezone.utc)
        roster = {
            "organizer": "club", "time_zone": "UTC",
            "request_cutoff": (now + timedelta(minutes=5)).isoformat(),
            "proposal_expiry": (now + timedelta(hours=1)).isoformat(),
            "assignments": [{"owner": name, "slot": f"S{i}"} for i, name in enumerate("ABC", 1)],
        }
        assert (await students[0].post("/rounds", json=roster)).status_code == 403
        created = await club.post("/rounds", json=roster)
        assert created.status_code == 201
        rid = created.json()["round_id"]
        path = f"/rounds/{rid}"
        assert (await club.get(path + "/me")).status_code == 403
        assert (await students[0].get(path + "/status")).status_code == 403
        targets = ["S2", "S3", "S1"]
        for api, target in zip(students, targets):
            saved = await api.put(path + "/me/preferences", json={"accepts": [target]})
            assert saved.status_code == 204

        assert (await club.get(path + "/simulation")).status_code == 409
        assert (await students[0].get(path + "/simulation")).status_code == 403
        # Advance only this round's deadline without relying on a sleep.
        with isolated_rounds.begin() as conn:
            conn.execute(text("UPDATE rounds SET request_cutoff = now() WHERE id = :rid"), {"rid": rid})
        before = (await club.get(path + "/status")).json()
        report = await club.get(path + "/simulation")
        assert report.status_code == 200 and report.headers["cache-control"] == "no-store"
        assert report.json()["direct_people"] == 0
        assert report.json()["scenarios"][0]["people"] == 3
        assert "S1" not in report.text and "accepts" not in report.text
        assert (await club.get(path + "/status")).json() == before
        plan = await club.post(path + "/plan")
        assert plan.status_code == 200
        version = plan.json()["version"]
        assert (await club.post(path + "/publish", json={"version": version})).status_code == 204
        assert (await club.get(path + "/simulation")).status_code == 409
        votes = []
        for api, target in zip(students, targets):
            offer = (await api.get(path + "/me")).json()["offer"]
            assert offer["offered_slot"] == target
            votes.append("/proposals/" + offer["proposal_id"] + "/votes")
        assert len(set(votes)) == 1
        accept = {"decision": "accept"}
        assert (await club.post(votes[0], json=accept)).status_code == 403
        for api in students[:2]:
            assert (await api.post(votes[0], json=accept)).status_code == 204
        assert (await club.get(path + "/schedule.csv")).status_code == 409
        assert (await students[0].get(path + "/me")).json()["slot"] == "S1"
        assert (await students[2].post(votes[0], json=accept)).status_code == 204
        for api, target in zip(students, targets):
            assert (await api.get(path + "/me")).json()["slot"] == target
            assert (await api.get(path + "/schedule.csv")).status_code == 403
        csv = await club.get(path + "/schedule.csv")
        assert csv.text.splitlines() == ["owner,slot", "C,S1", "A,S2", "B,S3"]


@pytest.mark.parametrize("winner", ["cancelled", "published"])
def test_cancel_and_publish_serialize(isolated_rounds, winner):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    from fastapi import HTTPException

    from backend.app.publication import CANCEL, PUBLISH, Version, cancel, publish

    rid = uuid4()
    params = {"rid": rid, "owner": "club", "version": 1}
    with isolated_rounds.begin() as conn:
        conn.execute(text("""
            INSERT INTO rounds (id, organizer, time_zone, request_cutoff, proposal_expiry,
                                phase, snapshot_version, frozen_plan)
            VALUES (:rid, 'club', 'UTC', now(), now() + interval '1 hour',
                    'frozen', 1, jsonb_build_object('cycles', jsonb_build_array()))
        """), params)
        conn.execute(text("INSERT INTO slots VALUES (:rid, 'S1'), (:rid, 'S2')"), params)
        conn.execute(text("INSERT INTO assignments VALUES (:rid, 'A', 'S1'), (:rid, 'B', 'S2')"), params)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with isolated_rounds.begin() as first:
            first.execute(text("SELECT id FROM rounds WHERE id = :rid FOR UPDATE"), params)
            if winner == "cancelled":
                pending = pool.submit(publish, rid, Version(version=1), "club")
            else:
                pending = pool.submit(cancel, rid, "club")
            deadline = monotonic() + 5
            while not first.scalar(text("""
                SELECT EXISTS (SELECT FROM pg_stat_activity
                               WHERE pg_backend_pid() = ANY(pg_blocking_pids(pid)))
            """)):
                first.execute(text("SELECT pg_stat_clear_snapshot()"))
                assert monotonic() < deadline, "Second operation did not wait on the round"
                sleep(0.02)
            assert first.scalar(CANCEL if winner == "cancelled" else PUBLISH, params) == rid
        with pytest.raises(HTTPException) as error:
            pending.result(timeout=10)
        assert error.value.status_code == 409
    with isolated_rounds.connect() as conn:
        assert conn.scalar(text("SELECT phase FROM rounds")) == winner
        events = conn.scalars(text("SELECT kind FROM round_activity WHERE kind <> 'assigned'")).all()
        assert events == ["cancelled" if winner == "cancelled" else "unmatched"] * 2


@pytest.mark.anyio
async def test_workspace_invitations(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        async def login(subject, email):
            api = await stack.enter_async_context(
                AsyncClient(transport=ASGITransport(app=app), base_url="https://test")
            )
            nonce = (await api.get("/auth/session")).json()["nonce"]
            token = provider(subject, nonce, email=email, email_verified=True, hd="campus.example")
            response = await api.post("/auth/google", json={"credential": token},
                                      headers={"X-Login-Nonce": nonce})
            assert response.status_code == 204
            return api

        admin = await login("club", "office@campus.example")
        student = await login("student", "a@campus.example")
        other = await login("other", "b@campus.example")
        org = (await admin.post("/organizations", json={"name": "Viva committee"})).json()["id"]
        path = f"/organizations/{org}/invitations"
        body = {"email": " A@Campus.example "}
        assert (await student.post(path, json=body)).status_code == 403
        assert (await student.get(path)).status_code == 403
        assert (await admin.post(path, json={**body, "role": "admin"})).status_code == 422
        invitation = (await admin.post(path, json=body)).json()
        invite_id = invitation["id"]
        assert (await admin.post(path, json=body)).status_code == 409
        accept = f"/invitations/{invite_id}/accept"
        assert (await other.get("/invitations")).json() == []
        assert (await other.post(accept)).status_code == 404
        assert (await student.get("/invitations")).json()[0]["id"] == invite_id
        assert (await admin.delete(f"{path}/{invite_id}")).status_code == 204
        assert (await student.post(accept)).status_code == 409
        expired = (await admin.post(path, json=body)).json()["id"]
        with isolated_rounds.begin() as db:
            db.execute(text("UPDATE organization_invitations SET expires_at = now() WHERE id = :id"),
                       {"id": expired})
        assert (await student.post(f"/invitations/{expired}/accept")).status_code == 409
        assert (await student.get("/organizations")).json() == []
        fresh = (await admin.post(path, json=body)).json()["id"]
        for _ in range(2):
            assert (await student.post(f"/invitations/{fresh}/accept")).status_code == 204
        assert (await admin.delete(f"{path}/{fresh}")).status_code == 409
        assert (await student.get("/invitations")).json() == []
        assert (await student.get("/organizations")).json() == [
            {"id": org, "name": "Viva committee", "role": "member"}
        ]

        audit = f"/organizations/{org}/history"
        assert (await student.get(audit)).status_code == 403
        events = (await admin.get(audit)).json()
        assert [(e["actor"], e["target"]) for e in events if e["action"] == "Accepted invitation"] == [
            ("student", fresh)
        ]
        assert [e["target"] for e in events if e["action"] == "Revoked invitation"] == [invite_id]

        now = datetime.now(timezone.utc)
        roster = {
            "organization_id": org, "organizer": "club", "time_zone": "UTC",
            "request_cutoff": (now + timedelta(minutes=5)).isoformat(),
            "proposal_expiry": (now + timedelta(hours=1)).isoformat(),
            "assignments": [{"owner": "A@Campus.Example", "slot": "S1"}, {"owner": "student", "slot": "S2"}],
        }
        duplicate = await admin.post("/rounds", json=roster)
        assert duplicate.status_code == 422
        assert duplicate.json()["detail"] == "Row 2 repeats a participant"
        roster["assignments"][1]["owner"] = "b@campus.example"
        assert (await admin.post("/rounds", json=roster)).status_code == 422
        roster["assignments"][1]["owner"] = "club"
        assert (await admin.post("/rounds", json=roster)).status_code == 201
        assert (await student.get("/rounds")).json()[0]["slot"] == "S1"


def test_competing_final_votes_share_the_students_calendar(isolated_rounds):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    proposals = [uuid4(), uuid4()]
    with isolated_rounds.begin() as conn:
        for pid, peer in zip(proposals, ["B", "C"]):
            params = {"rid": uuid4(), "pid": pid, "peer": peer}
            conn.execute(text("""
                INSERT INTO rounds (id, organizer, time_zone, request_cutoff, proposal_expiry)
                VALUES (:rid, 'club', 'UTC', now(), now() + interval '1 hour')
            """), params)
            conn.execute(text("""
                INSERT INTO slots VALUES (:rid, 'own', NULL, NULL),
                    (:rid, 'wanted', '2035-01-01T11:00Z', '2035-01-01T12:00Z')
            """), params)
            conn.execute(text("INSERT INTO assignments VALUES (:rid, 'A', 'own'), (:rid, :peer, 'wanted')"), params)
            conn.execute(text("""
                INSERT INTO proposals (id, round_id, snapshot_version, cycle_number, expires_at)
                VALUES (:pid, :rid, 1, 1, now() + interval '1 hour')
            """), params)
            conn.execute(text("""
                INSERT INTO proposal_members VALUES (:rid, :pid, 'A', 'own', 'wanted'),
                                                     (:rid, :pid, :peer, 'wanted', 'own')
            """), params)
            conn.execute(text("UPDATE rounds SET phase = 'published', snapshot_version = 1 WHERE id = :rid"), params)
            assert conn.scalar(text("SELECT cast_vote(:pid, :peer, 'accept')"), params) == "recorded"

    accept = text("SELECT cast_vote(:pid, 'A', 'accept')")

    def competing_vote():
        with isolated_rounds.begin() as second:
            second.execute(text("SET LOCAL lock_timeout = '7s'"))
            return second.scalar(accept, {"pid": proposals[1]})

    with ThreadPoolExecutor(max_workers=1) as pool:
        with isolated_rounds.begin() as first:
            assert first.scalar(accept, {"pid": proposals[0]}) == "recorded"
            pending = pool.submit(competing_vote)
            deadline = monotonic() + 5
            while not first.scalar(text("""
                SELECT EXISTS (SELECT FROM pg_stat_activity
                               WHERE pg_backend_pid() = ANY(pg_blocking_pids(pid)))
            """)):
                first.execute(text("SELECT pg_stat_clear_snapshot()"))
                assert monotonic() < deadline, "The final votes did not serialize"
                sleep(0.02)
        assert pending.result(timeout=8) == "schedule_conflict"
    with isolated_rounds.connect() as conn:
        assert sorted(conn.scalars(text("SELECT state FROM proposals"))) == ["confirmed", "invalidated"]
        assert sorted(conn.scalars(text("SELECT slot FROM assignments WHERE owner = 'A'"))) == ["own", "wanted"]
        assert conn.scalar(text("SELECT slot FROM assignments WHERE owner = 'C'")) == "wanted"


def test_three_requests_for_two_seats_conserve_capacity(isolated_rounds):
    from fastapi import HTTPException

    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster
    from backend.app.votes import Vote, vote

    now = datetime.now(timezone.utc)
    roster = Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=10),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [
            {"owner": actor, "slot": "Seat " + actor, "session_name": "AM" if actor in "ABC" else "PM"}
            for actor in "ABCDE"
        ],
    })
    rid = import_roster(isolated_rounds, roster)
    assert personal_round(rid, "A").available == ["Seat D", "Seat E"]
    with pytest.raises(HTTPException) as partial:
        save_preferences(rid, Choices(accepts=["Seat D"]), "A")
    assert partial.value.status_code == 422
    for actor in "ABCDE":
        save_preferences(rid, Choices(accepts=personal_round(rid, actor).available), actor)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff = now() WHERE id = :rid"), {"rid": rid})
    review = plan(rid, "club")
    assert sorted(map(len, review.slot_cycles)) == [2, 2]
    publish(rid, Version(version=review.version), "club")
    for actor in "ABCDE":
        offer = personal_round(rid, actor).offer
        if offer:
            vote(offer.proposal_id, Vote(decision="accept"), actor)
    with isolated_rounds.connect() as conn:
        rows = conn.execute(text("""
            SELECT a.owner, a.slot, s.session_name FROM assignments a JOIN slots s USING (round_id, slot)
            WHERE a.round_id = :rid
        """), {"rid": rid}).all()
        assert len(rows) == len({row.slot for row in rows}) == 5
        assert sorted(row.session_name for row in rows) == ["AM", "AM", "AM", "PM", "PM"]
        assert sum(row.session_name == "PM" and row.owner in "ABC" for row in rows) == 2


def test_personal_calendar_repeats_only_final_assignments(isolated_rounds):
    from backend.app.calendar import Destination, calendar, download, forget, remember
    from backend.app.roster import Roster, import_roster
    from fastapi import HTTPException, Response

    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "activity_type": "lab", "time_zone": "UTC",
        "request_cutoff": now + timedelta(minutes=10), "proposal_expiry": now + timedelta(hours=1),
        "weekly": {"weeks": 2},
        "assignments": [
            {"owner": owner, "slot": "Lab " + owner, "starts_at": now + timedelta(days=1),
             "ends_at": now + timedelta(days=1, hours=1)} for owner in "AB"
        ],
    }))
    with pytest.raises(HTTPException) as pending:
        download("A")
    assert pending.value.status_code == 409
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET phase='published' WHERE id=:rid"), {"rid": rid})
    first = calendar("A", Response())
    assert len(first.events) == 2
    assert first.events == calendar("A", Response()).events
    assert not calendar("club", Response()).events
    assert set(event.id for event in first.events).isdisjoint(event.id for event in calendar("B", Response()).events)
    content = download("A").body
    assert content.count(b"BEGIN:VEVENT") == 2
    assert b"Lab A" in content and b"Lab B" not in content
    destination = Destination(calendar_id="test@group.calendar.google.com")
    remember(destination, "A")
    assert calendar("A", Response()).calendar_id == destination.calendar_id
    assert calendar("B", Response()).calendar_id is None
    forget("A")
    assert calendar("A", Response()).calendar_id is None


def test_ranks_are_private_and_affect_the_frozen_plan(isolated_rounds):
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import plan
    from backend.app.roster import Roster, import_roster

    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": owner, "slot": "S" + owner} for owner in "ABC"],
    }))
    save_preferences(rid, Choices(accepts=["SB", "SC"], ranks={"SC": 1, "SB": 2}), "A")
    for actor in "BC":
        save_preferences(rid, Choices(accepts=["SA"]), actor)
        assert personal_round(rid, actor).ranks == {}
    assert personal_round(rid, "A").accepts == ["SC", "SB"]
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now() WHERE id=:rid"), {"rid": rid})
    result = plan(rid, "club")
    assert result.slot_cycles == [["SA", "SC"]]
    assert "ranks" not in result.model_dump()


def test_live_estimate_rechecks_membership_and_other_calendars(isolated_rounds):
    from backend.app.live import organizer_status
    from backend.app.preferences import Choices, save_preferences
    from backend.app.roster import Roster, import_roster

    org = uuid4()
    with isolated_rounds.begin() as conn:
        conn.execute(text("INSERT INTO organizations (id,name,created_by) VALUES (:org,'Lab','club')"), {"org": org})
        conn.execute(text("""
            INSERT INTO organization_members VALUES
                (:org, 'club', 'admin'), (:org, 'A', 'member'), (:org, 'B', 'member')
        """), {"org": org})
    now = datetime.now(timezone.utc)
    payload = {
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": actor, "slot": actor, "starts_at": now + timedelta(days=i),
                         "ends_at": now + timedelta(days=i, hours=1)} for i, actor in enumerate("AB", 1)],
    }
    rid = import_roster(isolated_rounds, Roster.model_validate(dict(payload, organization_id=org)))
    for owner, target in [("A", "B"), ("B", "A")]:
        save_preferences(rid, Choices(accepts=[target]), owner)
    assert organizer_status(rid, "club").projected_people == 2
    other = import_roster(isolated_rounds, Roster.model_validate({
        **payload, "assignments": [dict(payload["assignments"][1], owner="A"), {"owner": "C", "slot": "X"}],
    }))
    assert organizer_status(rid, "club").projected_people == 0
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET phase='cancelled' WHERE id=:id"), {"id": other})
    assert organizer_status(rid, "club").projected_people == 2
    with isolated_rounds.begin() as conn:
        conn.execute(text("DELETE FROM organization_members WHERE organization_id=:org AND subject='B'"), {"org": org})
    assert organizer_status(rid, "club").projected_people == 0


def test_faculty_approval_is_independent_versioned_and_revocable(isolated_rounds):
    from fastapi import HTTPException

    from backend.app.live import organizer_status
    from backend.app.organizations import (NewMember, OrganizationName, DelegateInput, add_member,
                                            create_organization, create_section, grant_delegate, revoke_delegate)
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, approve, plan, publish
    from backend.app.roster import Roster, SectionInput, import_roster
    from backend.app.votes import Vote, vote

    org = create_organization(OrganizationName(name="Faculty review"), "club").id
    section = create_section(org, SectionInput(department="CS", course="OS", semester="IV", section="A"), "club").id
    for person in "ABCDE":
        add_member(org, NewMember(subject=person, role="member"), "club")
    faculty = grant_delegate(org, section, DelegateInput(subject="E", role="faculty"), "club")
    grant_delegate(org, section, DelegateInput(subject="A", role="faculty"), "club")
    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organization_id": org, "section_id": section, "requires_faculty": True,
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=10),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": owner, "slot": owner} for owner in "ABCD"],
    }))
    for owner, target in zip("ABCD", "BADC"):
        save_preferences(rid, Choices(accepts=[target], pair_only=True), owner)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now() WHERE id=:rid"), {"rid": rid})
    frozen = plan(rid, "club")
    version = Version(version=frozen.version)
    assert organizer_status(rid, "E").review_slots == frozen.slot_cycles
    assert organizer_status(rid, "A").review_slots is None
    with pytest.raises(HTTPException) as missing:
        publish(rid, version, "club")
    assert missing.value.status_code == 409
    with pytest.raises(HTTPException) as own:
        approve(rid, version, "A")
    assert own.value.status_code == 403
    with pytest.raises(HTTPException) as stale:
        approve(rid, Version(version=0), "E")
    assert stale.value.status_code == 409
    approve(rid, version, "E")
    publish(rid, version, "club")
    for person in "ABC":
        vote(personal_round(rid, person).offer.proposal_id, Vote(decision="accept"), person)
    revoke_delegate(org, section, faculty.id, "club")
    assert personal_round(rid, "A").slot == "B"
    assert personal_round(rid, "C").offer.state == "invalidated"
    assert personal_round(rid, "D").slot == "D"
    with pytest.raises(HTTPException) as closed:
        vote(personal_round(rid, "D").offer.proposal_id, Vote(decision="accept"), "D")
    assert closed.value.status_code == 409


@pytest.mark.parametrize("last", ["accept", "decline"])
def test_team_votes_move_all_or_none(isolated_rounds, last):
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster
    from backend.app.votes import Vote, vote

    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name, "session_name": session, "team": team}
                        for team, session, members in [("Red", "AM", "AB"), ("Blue", "PM", "CD")]
                        for name in members],
    }))
    for person in "ABCD":
        current = personal_round(rid, person)
        assert current.team_size == 2
        save_preferences(rid, Choices(accepts=current.available), person)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now() WHERE id=:rid"), {"rid": rid})
    summary = plan(rid, "club")
    assert summary.slot_cycles == [["A", "C", "B", "D"]]
    publish(rid, Version(version=summary.version), "club")
    pid = personal_round(rid, "A").offer.proposal_id
    for person in "ABC":
        vote(pid, Vote(decision="accept"), person)
    assert [personal_round(rid, p).slot for p in "ABCD"] == list("ABCD")
    vote(pid, Vote(decision=last), "D")
    final = [personal_round(rid, p) for p in "ABCD"]
    assert len({p.slot for p in final}) == 4
    if last == "accept":
        assert {p.slot for p in final[:2]} == {"C", "D"}
        assert {p.slot for p in final[2:]} == {"A", "B"}
    else:
        assert [p.slot for p in final] == list("ABCD")


def test_waitlist_replacements_preserve_history_and_need_fresh_votes(isolated_rounds):
    from fastapi import HTTPException, Response
    from backend.app.preferences import Choices, my_rounds, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster
    from backend.app.votes import Vote, vote
    from backend.app.waitlist import join, leave

    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "ABCDEF"],
    }))
    for name in "ABCDEF":
        accepts = {"A": "BCDE", "F": "B"}.get(name, "A")
        save_preferences(rid, Choices(accepts=list(accepts)), name)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now() WHERE id=:rid"), {"rid": rid})
    summary = plan(rid, "club")
    assert summary.slot_cycles == [["A", "B"]]
    assert personal_round(rid, "D").unmatched_reason is None
    publish(rid, Version(version=summary.version), "club")
    assert personal_round(rid, "D").unmatched_reason == "overlap"
    assert personal_round(rid, "F").unmatched_reason == "no_cycle"
    assert personal_round(rid, "A").unmatched_reason is None
    with pytest.raises(HTTPException) as unavailable:
        join(rid, "A")
    assert unavailable.value.status_code == 409
    for name in "FCDE":
        join(rid, name)
    assert personal_round(rid, "D").queue_position == 3
    leave(rid, "C")
    assert personal_round(rid, "C").queue_position is None
    assert personal_round(rid, "D").queue_position == 2
    join(rid, "D")  # retry must not lose priority
    join(rid, "C")
    assert personal_round(rid, "C").queue_position == 4
    first = personal_round(rid, "A").offer
    accept, decline = Vote(decision="accept"), Vote(decision="decline")
    vote(first.proposal_id, accept, "A")
    vote(first.proposal_id, decline, "B")
    vote(first.proposal_id, decline, "B")
    second = personal_round(rid, "A").offer
    assert second.replacement and second.offered_slot == "D" and second.remaining == 2
    assert second.decision is None and second.proposal_id != first.proposal_id
    assert personal_round(rid, "B").offer.state == "declined"
    assert not personal_round(rid, "D").waiting
    assert personal_round(rid, "D").unmatched_reason is None
    vote(first.proposal_id, accept, "A")
    vote(second.proposal_id, decline, "D")
    third = personal_round(rid, "A").offer
    assert third.offered_slot == "E" and third.expires_at == first.expires_at
    vote(third.proposal_id, accept, "E")
    assert personal_round(rid, "A").slot == "A"
    vote(third.proposal_id, accept, "A")
    assert personal_round(rid, "A").slot == "E"
    assert personal_round(rid, "E").slot == "A"
    assert not personal_round(rid, "F").can_wait
    history = my_rounds("A", Response())
    assert len(history) == 1 and history[0].exchange.state == "confirmed"
    with pytest.raises(HTTPException) as closed:
        join(rid, "C")
    assert closed.value.status_code == 409


def test_two_concurrent_declines_cannot_claim_the_same_waiting_student(isolated_rounds):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from backend.app.live import organizer_status
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster
    from backend.app.votes import Vote, vote
    from backend.app.waitlist import join

    now = datetime.now(timezone.utc)
    choices = {"A": "BE", "B": "A", "C": "DE", "D": "C", "E": "AC"}
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in choices],
    }))
    for name, accepts in choices.items():
        save_preferences(rid, Choices(accepts=list(accepts)), name)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now() WHERE id=:rid"), {"rid": rid})
    summary = plan(rid, "club")
    assert summary.slot_cycles == [["A", "B"], ["C", "D"]]
    publish(rid, Version(version=summary.version), "club")
    join(rid, "E")
    barrier = Barrier(2, timeout=5)

    def decline(actor):
        pid = personal_round(rid, actor).offer.proposal_id
        barrier.wait()
        vote(pid, Vote(decision="decline"), actor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(decline, "BD"))
    current = organizer_status(rid, "club")
    assert current.cycles == ["declined", "declined", "pending"]
    assert current.exchanges[-1].replaces in {1, 2}
    assert not current.finalized
    assert personal_round(rid, "E").offer.offered_slot in {"A", "C"}


def test_preview_queue_recovery_and_retries(isolated_rounds, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import HTTPException
    from backend.app import jobs
    from backend.app.live import organizer_status
    from backend.app.roster import Roster, import_roster

    engine = isolated_rounds
    now = datetime.now(timezone.utc)
    rid = import_roster(engine, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))

    def request(generation, enabled=True):
        jobs.schedule_preview(rid, jobs.Request(version=0, generation=generation, enabled=enabled), "club")

    with pytest.raises(HTTPException) as denied:
        jobs.schedule_preview(rid, jobs.Request(version=0, enabled=True), "A")
    assert denied.value.status_code == 403
    request(0)
    request(0)
    assert organizer_status(rid, "club").preview_job.generation == 1
    assert not jobs.run_one(engine)
    request(1, False)
    with pytest.raises(HTTPException) as stale:
        request(0)
    assert stale.value.status_code == 409
    with engine.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now()"))
    assert not jobs.run_one(engine)
    request(2)

    def fail(conn, *args):
        conn.execute(text("UPDATE rounds SET title='incomplete'"))
        conn.execute(text("SELECT 1/0"))

    with monkeypatch.context() as patch:
        patch.setattr(jobs, "prepare", fail)
        for count in range(1, 4):
            with engine.begin() as conn:
                conn.execute(text("UPDATE preview_jobs SET run_at=now()"))
            assert jobs.run_one(engine)
            status = organizer_status(rid, "club")
            assert status.preview_job.attempts == count
            assert status.title != "incomplete"
            assert not jobs.run_one(engine)
    assert status.preview_job.state == "dead"
    request(3)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(jobs.run_one, [engine, engine]))
    assert sorted(results) == [False, True]
    status = organizer_status(rid, "club")
    assert status.phase == "frozen" and status.snapshot_version == 1 and not status.exchanges
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT state FROM preview_jobs")) == "done"
        conn.execute(text("UPDATE preview_jobs SET state='queued', run_at=now()"))
    assert jobs.run_one(engine)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT state FROM preview_jobs")) == "stale"
        assert conn.scalar(text("SELECT snapshot_version FROM rounds")) == 1


def test_outbox_rollback_restart_and_parallel_delivery(isolated_rounds):
    from concurrent.futures import ThreadPoolExecutor
    from backend.app.notifications import deliver, inbox_version
    from backend.app.preferences import mark_read
    from backend.app.roster import Roster, import_roster

    engine = isolated_rounds
    now = datetime.now(timezone.utc)
    rid = import_roster(engine, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))
    with engine.connect() as conn:
        event = conn.scalar(text("SELECT id FROM round_activity WHERE round_id=:rid AND owner='A'"), {"rid": rid})
        assert deliver(conn) == 2
        conn.rollback()  # process stopped after the write but before commit
    engine.dispose()
    assert inbox_version("A") == 0

    def run(_):
        with engine.begin() as conn:
            return deliver(conn)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(run, range(2))) == 2
    assert inbox_version("A") == inbox_version("B") == 1
    assert inbox_version("club") == 0
    engine.dispose()
    assert run(None) == 0
    with engine.connect() as conn:
        conn.execute(text("UPDATE round_activity SET read_at=now() WHERE id=:event"), {"event": event})
        conn.rollback()
    assert run(None) == 0
    mark_read(event, "A")
    mark_read(event, "A")
    assert run(None) == 1
    assert inbox_version("A") == 2 and inbox_version("B") == 1


@pytest.mark.anyio
async def test_two_api_processes_share_deadline_limits_and_socket_recovery(isolated_rounds, provider):
    import asyncio
    import socket
    import subprocess
    import sys
    from contextlib import contextmanager
    from time import monotonic

    from httpx import ConnectError
    from websockets.asyncio.client import connect
    from backend.app.auth import SESSION, signer
    from backend.app.limits import LIMIT, WINDOW
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster

    @contextmanager
    def instance():
        # Bind only inside the disposable integration container. Pass the open
        # socket so no other process can take the port between bind and startup.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            address = f"127.0.0.1:{sock.getsockname()[1]}"
            proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--fd", str(sock.fileno()),
                 "--no-access-log", "--log-level", "warning"], pass_fds=(sock.fileno(),),
            )
            try:
                yield address
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

    def headers(actor):
        return {"Cookie": SESSION + "=" + signer().dumps(actor)}

    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=3),
        "proposal_expiry": now + timedelta(minutes=5),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))
    save_preferences(rid, Choices(accepts=["B"]), "A")
    save_preferences(rid, Choices(accepts=["A"]), "B")
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now(), proposal_expiry=now()+interval '60 seconds'"))
    version = plan(rid, "club").version
    publish(rid, Version(version=version), "club")
    pid = personal_round(rid, "A").offer.proposal_id
    endpoint = f"/proposals/{pid}/votes"
    path = f"/rounds/{rid}"
    with instance() as one, instance() as two:
        async with AsyncClient(timeout=8, trust_env=False) as client:
            for address in [one, two]:
                for _ in range(150):
                    try:
                        response = await client.get(f"http://{address}{path}/me", headers=headers("A"))
                        assert response.status_code == 200
                        break
                    except (OSError, ConnectError):
                        await asyncio.sleep(.1)
                else:
                    pytest.fail("Test API did not start")

            def watch(address):
                return connect(f"ws://{address}{path}/events/me", origin=f"https://{address}",
                               additional_headers=headers("B"), proxy=None)

            async def accept(address, actor):
                return await client.post(f"http://{address}{endpoint}", headers=headers(actor),
                                         json={"decision": "accept"})

            async with watch(two) as socket_b:
                assert await asyncio.wait_for(socket_b.recv(), 5) == "refresh"
                start = monotonic()
                assert (await accept(one, "A")).status_code == 204
                burst = await asyncio.gather(*(accept([one, two][i % 2], "A") for i in range(LIMIT + 3)))
                elapsed = monotonic() - start
                assert sum(r.status_code == 204 for r in burst) == LIMIT - 1
                assert sum(r.status_code == 429 and r.headers["retry-after"] == str(WINDOW) for r in burst) == 4
                assert await asyncio.wait_for(socket_b.recv(), 6) == "refresh"
            assert (await accept(two, "B")).status_code == 204
            async with watch(one) as reconnected:
                assert await asyncio.wait_for(reconnected.recv(), 5) == "refresh"
                latest = await client.get(f"http://{one}{path}/me", headers=headers("B"))
                assert latest.json()["slot"] == "A"
            with isolated_rounds.begin() as conn:
                assert conn.scalar(text("SELECT count(*) FROM votes")) == 2
                conn.execute(text("UPDATE write_budgets SET resets_at=now() WHERE actor='A'"))
            assert (await accept(two, "A")).status_code == 204
            print(f"Two API processes: {LIMIT + 4} vote attempts in {elapsed:.3f}s, 4 limited")


def test_admin_health_is_scoped_and_recovers_after_delivery(isolated_rounds):
    from fastapi import HTTPException, Response
    from backend.app.health import health
    from backend.app.notifications import deliver
    from backend.app.organizations import NewMember, OrganizationName, add_member, create_organization
    from backend.app.roster import Roster, import_roster

    org, other = [create_organization(OrganizationName(name=name), "club").id for name in ("OS", "Networks")]
    for name in "AB":
        add_member(org, NewMember(subject=name, role="member"), "club")
    now = datetime.now(timezone.utc)
    import_roster(isolated_rounds, Roster.model_validate({
        "organization_id": org, "organizer": "club", "time_zone": "UTC",
        "request_cutoff": now + timedelta(minutes=5), "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))
    with pytest.raises(HTTPException) as denied:
        health(org, "A", Response())
    assert denied.value.status_code == 403
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE notification_outbox SET created_at=now()-interval '1 minute'"))
    assert health(org, "club", Response()).late_notifications == 2
    assert health(other, "club", Response()).late_notifications == 0
    with isolated_rounds.begin() as conn:
        assert deliver(conn) == 2
    assert not any(health(org, "club", Response()).model_dump().values())


def test_semester_analytics_scope_and_finalization(isolated_rounds):
    from fastapi import HTTPException, Response
    from backend.app.analytics import analytics, Proportion
    from backend.app.organizations import NewMember, OrganizationName, add_member, create_organization, create_section
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, SectionInput, import_roster
    from backend.app.votes import Vote, vote

    org, other = [create_organization(OrganizationName(name=name), "club").id for name in ("OS", "Networks")]
    section = create_section(org, SectionInput(department="CS", course="OS", semester="IV", section="A"), "club")
    names = [f"private-{i}" for i in range(10)]
    for name in names:
        add_member(org, NewMember(subject=name, role="member"), "club")
    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organization_id": org, "section_id": section.id, "organizer": "club", "time_zone": "UTC",
        "request_cutoff": now + timedelta(minutes=5), "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": str(i)} for i, name in enumerate(names)],
    }))
    for i, name in enumerate(names):
        target = str(i ^ 1)
        save_preferences(rid, Choices(accepts=[target], ranks={target: 1}), name)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now()"))
    publish(rid, Version(version=plan(rid, "club").version), "club")
    assert analytics(org, "club", Response()) == []
    for name in names:
        vote(personal_round(rid, name).offer.proposal_id, Vote(decision="accept"), name)
    with pytest.raises(HTTPException) as denied:
        analytics(org, names[0], Response())
    assert denied.value.status_code == 403
    assert analytics(other, "club", Response()) == []
    response = Response()
    term, = analytics(org, "club", response)
    assert response.headers["Cache-Control"] == "no-store"
    assert term.semester == "IV" and term.students == 10
    assert term.comparison[0].selected == term.comparison[0].baseline == Proportion(10, 10)
    assert term.proposals["confirmed"] == Proportion(5, 5)
    assert term.confirmation.proposals == 5 and term.satisfaction["first"] == Proportion(10, 10)
    assert "private-" not in term.model_dump_json()


@pytest.mark.anyio
async def test_credential_boundaries(isolated_rounds, provider):
    from backend.app.auth import SESSION, signer
    from backend.app.organizations import OrganizationName, create_organization
    from backend.app.roster import Roster, import_roster

    org, other = [create_organization(OrganizationName(name=name), "club").id for name in ("Lab", "Other")]
    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET organization_id=:org WHERE id=:id"), {"org": other, "id": rid})
    path = f"/organizations/{org}/keys"
    admin = {"Cookie": SESSION + "=" + signer().dumps("club")}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
        body = {"label": "Campus sync", "scope": "rounds:read"}
        assert (await client.post(path, json=body, headers={"Cookie": SESSION + "=" + signer().dumps("A")})).status_code == 403
        assert (await client.get("/v1/rounds", headers=admin)).status_code == 401
        created = await client.post(path, json=body, headers=admin)
        assert created.status_code == 201 and created.headers["cache-control"] == "no-store"
        secret = created.json()["token"]
        auth = {"Authorization": "Bearer " + secret}
        assert secret not in (await client.get(path, headers=admin)).text
        assert (await client.get("/v1/reports", headers=auth)).status_code == 403
        assert (await client.get("/v1/rounds", headers=auth)).json() == []
        with isolated_rounds.begin() as conn:
            conn.execute(text("UPDATE rounds SET organization_id=:org WHERE id=:id"), {"org": org, "id": rid})
        result = (await client.get("/v1/rounds?limit=1", headers=auth)).json()
        assert result[0]["id"] == str(rid) and "assignments" not in result[0]
        assert (await client.get(f"/v1/rounds?after={rid}", headers=auth)).json() == []
        assert (await client.delete(path + "/" + created.json()["id"], headers=admin)).status_code == 204
        assert (await client.get("/v1/rounds", headers=auth)).status_code == 401
        body["scope"] = "reports:read"
        report = await client.post(path, json=body, headers=admin)
        auth = {"Authorization": "Bearer " + report.json()["token"]}
        assert (await client.get("/v1/reports", headers=auth)).json() == []
        assert (await client.get("/v1/rounds", headers=auth)).status_code == 403
        with isolated_rounds.begin() as conn:
            conn.execute(text("UPDATE integration_keys SET expires_at=now()"))
        assert (await client.get("/v1/reports", headers=auth)).status_code == 401


def test_webhook_publication_retry_and_integrity(isolated_rounds, monkeypatch):
    from fastapi import HTTPException, Response
    from requests import Session, Response as Receipt
    from backend.app.organizations import OrganizationName, create_organization, add_member, NewMember
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster
    from backend.app.webhooks import Setting, configure, deliver, status
    from examples.campus_client import verify_publication

    org = create_organization(OrganizationName(name="Webhooks"), "club").id
    with pytest.raises(HTTPException) as unconfigured:
        configure(org, Setting(enabled=True), "club")
    assert unconfigured.value.status_code == 409
    monkeypatch.setenv("WEBHOOK_ORG", str(org))
    configure(org, Setting(enabled=True), "club")
    now = datetime.now(timezone.utc)
    for name in "AB":
        add_member(org, NewMember(subject=name, role="member"), "club")
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organization_id": org, "organizer": "club", "time_zone": "UTC",
        "request_cutoff": now + timedelta(minutes=5), "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now()"))
    version = Version(version=plan(rid, "club").version)
    assert status(org, "club", Response()).queued == 0
    publish(rid, version, "club")
    publish(rid, version, "club")
    assert status(org, "club", Response()).queued == 1
    secret = os.urandom(32)
    delivered = []
    session = Session()

    def receive(url, data, headers, **options):
        assert not options["allow_redirects"]
        stamp, sig = headers["X-Slot-Time"], headers["X-Slot-Signature"]
        with pytest.raises(ValueError):
            verify_publication(data + b" ", stamp, sig, secret, str(org))
        with pytest.raises(ValueError):
            verify_publication(data, "0", sig, secret, str(org))
        event = verify_publication(data, stamp, sig, secret, str(org))
        assert event["round_id"] == str(rid) and "owner" not in event
        delivered.append(event["id"])
        receipt = Receipt()
        receipt.status_code = 503 if len(delivered) == 1 else 204
        receipt._content_consumed = True
        return receipt

    monkeypatch.setattr(session, "post", receive)
    args = (isolated_rounds, org, "https://example.invalid/receiver", secret, session)
    assert deliver(*args)
    assert not deliver(*args)
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE publication_events SET due_at=now()"))
    assert deliver(*args)
    assert delivered[0] == delivered[1]
    assert not deliver(*args)
    assert status(org, "club", Response()).queued == 0


def test_rollback_preserves_existing_round_and_refuses_to_drop_credentials(isolated_rounds):
    from fastapi import Response
    from sqlalchemy.exc import DBAPIError
    from backend.app.integrations import NewKey, issue
    from backend.app.organizations import OrganizationName, create_organization
    from backend.app.roster import Roster, import_roster

    now = datetime.now(timezone.utc)
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(hours=1),
        "assignments": [{"owner": name, "slot": name} for name in "AB"],
    }))
    config = Config("alembic.ini")
    command.downgrade(config, "0029_write_budgets")
    with isolated_rounds.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0029_write_budgets"
        assert conn.scalar(text("SELECT count(*) FROM assignments WHERE round_id=:r"), {"r": rid}) == 2
    command.upgrade(config, "head")
    org = create_organization(OrganizationName(name="Release check"), "club").id
    issue(org, NewKey(scope="rounds:read", label="Temporary"), "club", Response())
    with pytest.raises(DBAPIError, match="preserve integration history"):
        command.downgrade(config, "0029_write_budgets")
    with isolated_rounds.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM integration_keys")) == 1
        assert conn.scalar(text("SELECT count(*) FROM assignments WHERE round_id=:r"), {"r": rid}) == 2


@pytest.mark.anyio
async def test_concurrent_full_rosters_keep_all_assignments(isolated_rounds, provider):
    """Local ASGI traffic with real PostgreSQL. Excludes network and browser latency."""
    import asyncio
    from math import ceil
    from time import perf_counter

    from backend.app.auth import SESSION, signer
    from backend.app.roster import Roster, import_roster

    engine = isolated_rounds
    now = datetime.now(timezone.utc)
    rounds = {}
    for group in range(6):
        people = [f"synthetic-{group}-{i}" for i in range(18)]
        rid = import_roster(engine, Roster.model_validate({
            "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
            "proposal_expiry": now + timedelta(hours=1),
            "assignments": [{"owner": name, "slot": str(i)} for i, name in enumerate(people)],
        }))
        rounds[rid] = people

    timings = {}
    limit = asyncio.Semaphore(6)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
        async def send(stage, actor, path, method="GET", body=None):
            headers = {"Cookie": SESSION + "=" + signer().dumps(actor)}
            async with limit:
                start = perf_counter()
                result = await client.request(method, path, headers=headers, json=body)
                timings.setdefault(stage, []).append((perf_counter() - start) * 1000)
            assert result.status_code in (200, 204)
            return result.json() if result.status_code == 200 else None

        await asyncio.gather(*(send("choices", person, f"/rounds/{rid}/me/preferences", "PUT",
                                    {"accepts": [str(index ^ 1)]})
                               for rid, people in rounds.items() for index, person in enumerate(people)))
        with engine.begin() as conn:
            conn.execute(text("UPDATE rounds SET request_cutoff=now()"))

        async def publish_round(rid):
            summary = await send("freeze", "club", f"/rounds/{rid}/plan", "POST")
            assert len(summary["slot_cycles"]) == 9
            await send("publish", "club", f"/rounds/{rid}/publish", "POST", {"version": summary["version"]})

        await asyncio.gather(*(publish_round(rid) for rid in rounds))

        async def accept(rid, person, index):
            offer = (await send("read", person, f"/rounds/{rid}/me"))["offer"]
            assert offer["offered_slot"] == str(index ^ 1)
            await send("vote", person, f"/proposals/{offer['proposal_id']}/votes", "POST", {"decision": "accept"})

        await asyncio.gather(*(accept(rid, person, index) for rid, people in rounds.items()
                               for index, person in enumerate(people)))
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM proposals WHERE state='confirmed'")) == 54
        assert conn.scalar(text("SELECT count(*) FROM votes")) == 108
        assigned = dict(conn.execute(text("SELECT owner, slot FROM assignments")).tuples().all())
        assert assigned == {person: str(index ^ 1) for people in rounds.values() for index, person in enumerate(people)}
    for stage, samples in timings.items():
        print(f"Local ASGI {stage} n={len(samples)} p95={sorted(samples)[ceil(.95 * len(samples))-1]:.1f} ms")


def test_local_campus_demo(isolated_rounds):
    from backend.app.preferences import MY_ROUNDS, RoundSummary
    from examples.seed_demo import seed

    owner = "123456789"
    with isolated_rounds.begin() as conn:
        with pytest.raises(ValueError, match="one Google organizer"):
            seed(conn, "123,456")
        seed(conn, owner)
        with pytest.raises(ValueError, match="empty installation"):
            seed(conn, owner)
        rows = conn.execute(MY_ROUNDS, {"owner": owner}).mappings().all()
        assert len(rows) == 5
        rounds = {row["activity_type"]: RoundSummary.model_validate(row) for row in rows}
        assert all(r.title.startswith("Demo · ") and r.organizing for r in rounds.values())
        assert rounds["interview"].exchange.state == "pending"
        assert rounds["interview"].exchange.decision is None
        assert rounds["viva"].exchange.state == "declined"
        assert len(rounds["lab"].extra) == 3
        assert rounds["workshop"].phase == "open"
        assert conn.scalar(text("SELECT count(*) FROM market_listings")) == 4
        assert conn.scalar(text("SELECT count(*) FROM votes WHERE owner=:owner"), {"owner": owner}) == 0
        assert conn.scalar(text("SELECT count(*) FROM proposals WHERE state='confirmed'")) == 3
        plan = conn.scalar(text("SELECT frozen_plan FROM rounds WHERE phase='frozen'"))
        assert plan["greedy_count"] == 2
        assert [len(cycle) for cycle in plan["cycles"]] == [3, 3]
        pid = conn.scalar(text("SELECT id FROM proposals WHERE state='pending'"))
        assert conn.scalar(text("SELECT cast_vote(:pid, :owner, 'accept')"),
                           {"pid": pid, "owner": owner}) == "recorded"
        assert conn.scalar(text("SELECT count(*) FROM proposals WHERE state='confirmed'")) == 4


def test_unmatched_reason_uses_the_frozen_schedule_and_supports_legacy_plans(isolated_rounds):
    from backend.app.preferences import Choices, personal_round, save_preferences
    from backend.app.publication import Version, plan, publish
    from backend.app.roster import Roster, import_roster

    now = datetime.now(timezone.utc)
    start = now + timedelta(days=2)

    def create(owners, times):
        return import_roster(isolated_rounds, Roster.model_validate({
            "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
            "proposal_expiry": now + timedelta(hours=1),
            "assignments": [{"owner": name, "slot": name, "starts_at": at,
                             "ends_at": at + timedelta(minutes=15)}
                            for name, at in zip(owners, times, strict=True)],
        }))

    rid = create("AB", [start, start + timedelta(hours=1)])
    save_preferences(rid, Choices(accepts=["B"]), "A")
    create("AC", [start + timedelta(hours=1), start + timedelta(hours=2)])
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now() WHERE id=:rid"), {"rid": rid})
    summary = plan(rid, "club")
    publish(rid, Version(version=summary.version), "club")
    assert personal_round(rid, "A").unmatched_reason == "conflict"
    assert personal_round(rid, "B").unmatched_reason == "no_choices"
    with isolated_rounds.begin() as conn:
        conn.execute(text("UPDATE rounds SET frozen_plan=frozen_plan - 'unmatched' WHERE id=:rid"), {"rid": rid})
    assert personal_round(rid, "A").unmatched_reason is None
