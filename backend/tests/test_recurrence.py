from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend.app.recurrence import Weekly, expand


def calendar(**rules):
    return expand(Weekly(weeks=4, **rules), ZoneInfo("America/New_York"),
                  datetime.fromisoformat("2030-01-01T12:00:00+00:00"),
                  {"Lab": (datetime.fromisoformat("2040-03-04T10:00:00-05:00"),
                           datetime.fromisoformat("2040-03-04T11:00:00-05:00"))})["Lab"]


def test_dst_holiday_and_a_makeup_class():
    dates = calendar(holidays=["2040-03-18"], changes=[
        {"session": "Lab", "on": "2040-03-25", "move_to": "2040-03-26T16:00-04:00"},
    ])
    assert [(d.starts_at.day, d.starts_at.hour) for d in dates] == [(4, 15), (11, 14), (26, 20)]
    assert all((d.ends_at - d.starts_at).total_seconds() == 3600 for d in dates)


@pytest.mark.parametrize("change", [
    {"session": "Other", "on": "2040-03-04"},
    {"session": "Lab", "on": "2040-03-12"},
    {"session": "Lab", "on": "2040-03-04", "move_to": "2040-03-11T10:30-04:00"},
    {"session": "Lab", "on": "2040-03-04", "move_to": "2040-03-18T12:30-04:00"},
])
def test_invalid_change_rejected(change):
    with pytest.raises(ValueError):
        calendar(holidays=["2040-03-18"], changes=[change])


def test_skip_one_meeting():
    assert len(calendar(changes=[{"session": "Lab", "on": "2040-03-11"}])) == 3
