"""Read one small, flat Excel roster without persisting uploaded files."""

from datetime import datetime
from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from openpyxl import load_workbook
from sqlalchemy import text

from .auth import can_create
from .planner import LIVE_LIMIT
from .preferences import User, database

router = APIRouter()
MAX_UPLOAD = 65536
HEADER = ["owner", "slot", "starts_at", "ends_at"]


def cell_text(cell, row: int, column: int) -> str:
    if cell.data_type in {"f", "e"}:
        raise ValueError(f"Row {row} contains a formula or cell error. Paste values only.")
    if column >= 2 and isinstance(cell.value, datetime):
        if cell.value.second or cell.value.microsecond:
            raise ValueError(f"Row {row} needs times in whole minutes")
        return cell.value.isoformat(timespec="minutes")
    if not isinstance(cell.value, str) or not cell.value.strip():
        raise ValueError(f"Row {row} needs text in {HEADER[column]}. Format roster IDs as text to keep leading zeros.")
    return cell.value.strip()


def read_excel(data: bytes) -> list[dict[str, str]]:
    try:
        with ZipFile(BytesIO(data)) as archive:
            parts = archive.infolist()
            if len(parts) > 80 or sum(part.file_size for part in parts) > 1_048_576:
                raise ValueError("Workbook is too large. Copy the rows into a blank workbook.")
            if any(part.flag_bits & 1 or part.filename.endswith(".bin") for part in parts):
                raise ValueError("Choose an unencrypted workbook without macros")
        book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Choose a valid .xlsx workbook") from exc
    try:
        if len(book.sheetnames) != 1 or len(book.worksheets) != 1 or book.active.sheet_state != "visible":
            raise ValueError("Use one visible worksheet per import")
        sheet = book.active
        if (sheet.max_column or 0) > 4 or (sheet.max_row or 0) > LIVE_LIMIT + 1:
            raise ValueError(f"Use at most four columns and {LIVE_LIMIT} participants")
        sheet.reset_dimensions()
        rows = []
        header = []
        for number, cells in enumerate(sheet.iter_rows(max_col=5, max_row=LIVE_LIMIT + 2), 1):
            if number > LIVE_LIMIT + 1:
                raise ValueError(f"Import at most {LIVE_LIMIT} participants")
            if number == 1:
                header = [str(c.value).strip().lower() for c in cells if c.value is not None]
                if header not in (HEADER[:2], HEADER) or any(c.value is None for c in cells[:len(header)]):
                    raise ValueError("Use owner,slot and optionally starts_at,ends_at in the first row")
                continue
            if any(c.value is not None for c in cells[len(header):]):
                raise ValueError(f"Row {number} has extra fields")
            rows.append({key: cell_text(cells[i], number, i) for i, key in enumerate(header)})
        if not rows:
            raise ValueError("The workbook has no participants")
        return rows
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Could not parse the worksheet. Export a fresh workbook.") from exc
    finally:
        book.close()


def authorize(owner: str, organization_id: UUID | None) -> None:
    if organization_id is None:
        allowed = can_create(owner)
    else:
        with database().connect() as conn:
            allowed = conn.scalar(text("SELECT organization_access(:org, :owner, true)"),
                                  {"org": organization_id, "owner": owner})
    if not allowed:
        raise HTTPException(403, "Only organizers can preview imports")


@router.post("/imports/excel")
async def preview(request: Request, response: Response, owner: User,
                  organization_id: UUID | None = None) -> list[dict[str, str]]:
    await run_in_threadpool(authorize, owner, organization_id)
    response.headers["Cache-Control"] = "no-store"
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Choose a workbook up to 64 KB")
        data.extend(chunk)
    try:
        return await run_in_threadpool(read_excel, bytes(data))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
