from datetime import datetime, timezone

import pytest

from backend.app.calendar import Event, FINAL_EVENTS, ical


def test_unicode_folding_escaping_and_utc():
    event = Event(id="a" * 64, title="प्रयोगशाला" * 15 + "\r\nEND:VEVENT", venue="Hall, A; 2",
                  slot="A\\B", starts_at="2030-01-01T11:00+05:30", ends_at="2030-01-01T11:30+05:30")
    result = ical([event], datetime.now(timezone.utc))
    assert all(len(line.encode()) <= 75 for line in result.split("\r\n"))
    lines = result.replace("\r\n ", "").split("\r\n")
    assert lines.count("END:VEVENT") == 1
    assert "DTSTART:20300101T053000Z" in lines
    assert "LOCATION:Hall\\, A\\; 2" in lines
    assert "DESCRIPTION:A\\\\B" in lines
    assert lines[-2:] == ["END:VCALENDAR", ""]


def test_only_settled_personal_dates_export(offers):
    query = str(FINAL_EVENTS.bindparams(owner="A").compile(compile_kwargs={"literal_binds": True})) + ";"
    offers("UPDATE slots SET starts_at = now(), ends_at = now() + interval '1 hour';")
    assert 'slot = "' not in offers(query)
    offers("UPDATE proposals SET state = 'declined';")
    result = offers(query)
    assert result.count('slot = "') == 1
    assert 'slot = "S1"' in result


@pytest.mark.anyio
async def test_calendar_requires_authentication(client):
    for path in ["/calendar", "/calendar/schedule.ics"]:
        assert (await client.get(path)).status_code == 401
