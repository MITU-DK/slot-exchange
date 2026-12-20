from typing_extensions import NotRequired, TypedDict


class Participant(TypedDict):
    owner: str
    slot: str
    accepts: list[str]
    team: NotRequired[str | None]
    pair_only: NotRequired[bool]
    ranks: NotRequired[dict[str, int] | None]


def _identifier(value: object, field: str, number: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Row {number}: {field} must be a nonblank string")
    return value


def validate_round(rows: object) -> None:
    if not isinstance(rows, list):
        raise ValueError("participants must be a list")

    owners: set[str] = set()
    slots: set[str] = set()
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Row {number}: expected a participant object")
        owner = _identifier(row.get("owner"), "owner", number)
        slot = _identifier(row.get("slot"), "slot", number)
        if owner in owners:
            raise ValueError(f"Row {number}: duplicate owner {owner}")
        if slot in slots:
            raise ValueError(f"Row {number}: duplicate slot {slot}")
        if not isinstance(row.get("accepts"), list):
            raise ValueError(f"Row {number}: accepts must be a list")
        owners.add(owner)
        slots.add(slot)

    # A preference may refer to a slot assigned later in the roster.
    for number, row in enumerate(rows, start=1):
        seen: set[str] = set()
        for choice in row["accepts"]:
            target = _identifier(choice, "preference", number)
            if target == row["slot"]:
                raise ValueError(
                    f"Row {number}: {row['owner']} cannot request their own slot {target}"
                )
            if target not in slots:
                raise ValueError(f"Row {number}: unknown slot {target}")
            if target in seen:
                raise ValueError(f"Row {number}: duplicate preference {target}")
            seen.add(target)
