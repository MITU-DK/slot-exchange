"""Saving choices locks the round only as long as a freeze needs, and never lets two saves by one student interleave."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as Timeout
from datetime import datetime, timedelta, timezone
from time import sleep

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from backend.app.preferences import Choices, save_preferences
from backend.app.roster import Roster, import_roster


def make_round(engine, people=("A", "B", "C", "D")):
    now = datetime.now(timezone.utc)
    return import_roster(engine, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(minutes=30),
        "assignments": [{"owner": name, "slot": "S" + name} for name in people],
    }))


def stored(engine, rid, owner):
    with engine.connect() as conn:
        return sorted(conn.scalars(text("SELECT slot FROM preferences WHERE round_id=:r AND owner=:o"), {"r": rid, "o": owner}))


def test_two_students_can_save_at_the_same_moment(isolated_rounds):
    rid = make_round(isolated_rounds)
    with ThreadPoolExecutor(max_workers=1) as pool:
        # This transaction stands in for another student's save that has not committed yet.
        with isolated_rounds.begin() as other:
            other.execute(text("SELECT 1 FROM rounds WHERE id=:r FOR SHARE"), {"r": rid})
            pending = pool.submit(save_preferences, rid, Choices(accepts=["SA"]), "B")
            try:
                pending.result(timeout=3)
            except Timeout:
                pytest.fail("A save waited for another student's save")
    assert stored(isolated_rounds, rid, "B") == ["SA"]


def test_a_save_waits_for_a_freeze_then_sees_that_choices_are_closed(isolated_rounds):
    rid = make_round(isolated_rounds)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with isolated_rounds.begin() as freezing:
            freezing.execute(text("SELECT 1 FROM rounds WHERE id=:r FOR UPDATE"), {"r": rid})
            pending = pool.submit(save_preferences, rid, Choices(accepts=["SA"]), "B")
            sleep(1)
            assert not pending.done(), "A save went ahead while the round was being frozen"
            freezing.execute(text("UPDATE rounds SET phase='frozen' WHERE id=:r"), {"r": rid})
        with pytest.raises(HTTPException) as refused:
            pending.result(timeout=5)
    assert refused.value.status_code == 409
    assert stored(isolated_rounds, rid, "B") == []


def test_double_clicks_by_one_student_end_with_exactly_one_complete_answer(isolated_rounds):
    rid = make_round(isolated_rounds)
    answers = [["SB"], ["SC"], ["SD"], ["SB", "SC"], ["SC", "SD"], ["SB", "SD"], ["SB", "SC", "SD"], ["SD"]]
    with ThreadPoolExecutor(max_workers=len(answers)) as pool:
        futures = [pool.submit(save_preferences, rid, Choices(accepts=a), "A") for a in answers]
        for future in futures:
            future.result(timeout=20)  # no unique-key error or deadlock
    assert stored(isolated_rounds, rid, "A") in [sorted(a) for a in answers]
