from copy import deepcopy

import pytest

from backend.app.rounds import Participant, validate_round


def test_accepts_six_person_round(participants: list[Participant]) -> None:
    validate_round(participants)


def test_rejects_own_slot_among_valid_choices(participants: list[Participant]) -> None:
    participants[0]["accepts"].append("S1")

    with pytest.raises(ValueError, match="A cannot request their own slot S1"):
        validate_round(participants)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"owner": "A"}, "duplicate owner A"),
        ({"slot": "S1"}, "duplicate slot S1"),
        ({"accepts": ["S1", "S5", "S1"]}, "duplicate preference S1"),
        ({"accepts": ["S9"]}, "unknown slot S9"),
        ({"owner": "  "}, "owner"),
        ({"owner": 7}, "owner"),
        ({"slot": ""}, "slot"),
        ({"slot": None}, "slot"),
        ({"accepts": "S1"}, "accepts"),
        ({"accepts": None}, "accepts"),
        ({"accepts": [" "]}, "preference"),
        ({"accepts": [["S1"]]}, "preference"),
    ],
)
def test_rejects_invalid_second_row_without_mutation(
    participants: list[Participant], changes: dict[str, object], error: str
) -> None:
    rows = [dict(row) for row in participants]
    rows[1].update(changes)
    original = deepcopy(rows)

    with pytest.raises(ValueError, match=f"Row 2: {error}"):
        validate_round(rows)

    assert rows == original


@pytest.mark.parametrize("field", ["owner", "slot", "accepts"])
def test_rejects_missing_field(field: str) -> None:
    row = {"owner": "A", "slot": "S1", "accepts": []}
    del row[field]

    with pytest.raises(ValueError, match=f"Row 1: {field}"):
        validate_round([row])


@pytest.mark.parametrize(
    ("rows", "error"),
    [(None, "participants"), ({}, "participants"), ([None], "Row 1:")],
)
def test_rejects_malformed_input(rows: object, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        validate_round(rows)


def test_accepts_forward_reference_to_opted_out_owner() -> None:
    rows = [
        {"owner": "A", "slot": "S1", "accepts": ["S2"]},
        {"owner": "B", "slot": "S2", "accepts": []},
    ]
    original = deepcopy(rows)

    validate_round(rows)

    assert rows == original


def test_accepts_empty_round() -> None:
    validate_round([])
