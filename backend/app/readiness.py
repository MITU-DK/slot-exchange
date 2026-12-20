"""Deployment checks shared by Compose and the HTTPS smoke test."""

import os
from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .auth import signer
from .preferences import database

router = APIRouter()


@lru_cache
def expected_revision() -> str:
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    revision = ScriptDirectory(str(migrations)).get_current_head()
    if not revision:
        raise RuntimeError("Missing migration head")
    return revision


@router.get("/ready")
def ready(response: Response) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    signer()
    configured = bool(os.getenv("GOOGLE_CLIENT_ID", "").strip())
    mode = os.getenv("AUTH_MODE", "auto")
    if mode not in ("auto", "google"):
        raise HTTPException(503, "Unknown authentication mode")
    if mode == "google" and not configured:
        raise HTTPException(503, "Google client ID required")
    try:
        with database().connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    except SQLAlchemyError as error:
        raise HTTPException(503, "Round database unavailable") from error
    if revision != expected_revision():
        raise HTTPException(503, "Round database migrations incomplete")
    return {"status": "ready", "authentication": "google" if configured else "demo"}
