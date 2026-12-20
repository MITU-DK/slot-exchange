import pytest

from backend.app.cycles import find_cycles
from backend.app.rounds import Participant


def test_six_person_round(participants: list[Participant]) -> None:
    assert find_cycles(participants) == {
        ("A", "B"),
        ("A", "C", "D"),
        ("B", "E", "F"),
    }


def test_rotations_collapse_without_reversing_direction() -> None:
    rows: list[Participant] = [
        {"owner": "C", "slot": "morning", "accepts": ["evening"]},
        {"owner": "B", "slot": "evening", "accepts": ["noon"]},
        {"owner": "A", "slot": "noon", "accepts": ["morning"]},
    ]
    assert find_cycles(rows) == {("A", "C", "B")}


def test_both_directions_are_possible_on_the_same_three_people() -> None:
    rows: list[Participant] = [
        {"owner": "A", "slot": "1", "accepts": ["2", "3"]},
        {"owner": "B", "slot": "2", "accepts": ["1", "3"]},
        {"owner": "C", "slot": "3", "accepts": ["1", "2"]},
    ]
    assert find_cycles(rows) == {
        ("A", "B"), ("A", "C"), ("B", "C"),
        ("A", "B", "C"), ("A", "C", "B"),
    }


def test_four_person_cycle_is_excluded() -> None:
    assert find_cycles([
        {"owner": "A", "slot": "1", "accepts": ["2"]},
        {"owner": "B", "slot": "2", "accepts": ["3"]},
        {"owner": "C", "slot": "3", "accepts": ["4"]},
        {"owner": "D", "slot": "4", "accepts": ["1"]},
    ]) == set()


def test_opt_out_breaks_only_the_affected_cycle(participants: list[Participant]) -> None:
    participants[3]["accepts"] = []
    assert find_cycles(participants) == {("A", "B"), ("B", "E", "F")}


def test_invalid_round_is_rejected_before_discovery() -> None:
    with pytest.raises(ValueError, match="unknown slot X"):
        find_cycles([{"owner": "A", "slot": "1", "accepts": ["X"]}])
