"""Expand weekly lab meetings using the local calendar of the event."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session: str = Field(min_length=1)
    on: date
    move_to: AwareDatetime | None = None


class Weekly(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weeks: int = Field(strict=True, ge=2, le=52)
    holidays: list[date] = Field(default_factory=list, max_length=100)
    changes: list[Change] = Field(default_factory=list, max_length=100)


class Meeting(BaseModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime


def expand(weekly: Weekly, zone: ZoneInfo, deadline: datetime,
           sessions: dict[str, tuple[datetime, datetime]]) -> dict[str, list[Meeting]]:
    changes = {(change.session, change.on): change.move_to for change in weekly.changes}
    if len(changes) != len(weekly.changes):
        raise ValueError("Only one change is allowed per session and date")
    holidays = set(weekly.holidays)
    result = {}
    for name, (start, end) in sessions.items():
        local = start.astimezone(zone)
        duration = end.astimezone(timezone.utc) - start.astimezone(timezone.utc)
        meetings = []
        for index in range(weekly.weeks):
            wall = local + timedelta(weeks=index) if index else local
            key = (name, wall.date())
            if key in changes:
                replacement = changes.pop(key)
                if replacement is None:
                    continue
                wall = replacement.astimezone(zone)
                if wall.date() in holidays:
                    raise ValueError("A replacement cannot fall on a holiday")
            elif wall.date() in holidays:
                continue
            instant = wall.astimezone(timezone.utc)
            if instant.astimezone(zone) != wall:
                raise ValueError(f"Local time does not exist on {wall.date()}. Move or skip this meeting.")
            if instant < deadline:
                raise ValueError("A replacement cannot start before the response deadline")
            meetings.append(Meeting(starts_at=instant, ends_at=instant + duration))
        if not meetings:
            raise ValueError(f"{name} has no meetings after holidays and exceptions")
        meetings.sort(key=lambda item: item.starts_at)
        if any(a.ends_at > b.starts_at for a, b in zip(meetings, meetings[1:])):
            raise ValueError(f"Two meetings of {name} overlap")
        result[name] = meetings
    if changes:
        raise ValueError("Check the session and original date of each change")
    return result
