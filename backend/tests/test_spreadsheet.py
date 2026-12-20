from datetime import datetime
from io import BytesIO

import pytest
from openpyxl import Workbook

from backend.app.auth import current_user
from backend.app.main import app
from backend.app.spreadsheet import read_excel


def workbook(*rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def test_times_and_text_ids():
    content = workbook(["owner", "slot", "starts_at", "ends_at"],
                       ["001", "Room 2", datetime(2035, 6, 1, 9), datetime(2035, 6, 1, 10)])
    assert read_excel(content) == [{
        "owner": "001", "slot": "Room 2", "starts_at": "2035-06-01T09:00", "ends_at": "2035-06-01T10:00",
    }]


@pytest.mark.parametrize("bad", [[1, "S2"], ["B", "=1+1"], ["B", None], ["B", "S2", "extra"]])
def test_invalid_last_row_rejects_the_batch(bad):
    with pytest.raises(ValueError):
        read_excel(workbook(["owner", "slot"], ["A", "S1"], bad))


@pytest.mark.anyio
async def test_excel_preview_is_private_and_bounded(client, monkeypatch):
    path = "/imports/excel"
    data = workbook(["owner", "slot"], ["A", "S1"])
    assert (await client.post(path, content=data)).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "club")
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "other")
    assert (await client.post(path, content=data)).status_code == 403
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "club")
    assert (await client.post(path, content=b"broken")).status_code == 422
    assert (await client.post(path, content=b"x" * 65537)).status_code == 413
    response = await client.post(path, content=data)
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [{"owner": "A", "slot": "S1"}]


def test_workbook_accepts_200_assignments_and_rejects_201():
    rows = [[f"student-{i}", f"seat-{i}"] for i in range(201)]
    imported = read_excel(workbook(["owner", "slot"], *rows[:200]))
    assert len(imported) == 200 and imported[-1]["slot"] == "seat-199"
    with pytest.raises(ValueError, match="200 participants"):
        read_excel(workbook(["owner", "slot"], *rows))
