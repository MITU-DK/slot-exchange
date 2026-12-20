"""Stateless public demo. Only the six sample students can exchange slots."""
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .planner import compare_plans

app = FastAPI(openapi_url=None)
app.mount("/assets", StaticFiles(directory="dist/assets"))
sample = json.loads(Path("round.json").read_text())["participants"]


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str
    slot: str
    accepts: list[str] = Field(max_length=5)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    participants: list[Choice] = Field(min_length=6, max_length=6)


@app.get("/")
@app.get("/demo")
@app.get("/demo/participant")
def page():
    return FileResponse("dist/index.html", headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    return {"status": "ready", "mode": "sample"}


@app.post("/preview")
async def preview(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            raise HTTPException(413, "Sample request too large")
        body.extend(chunk)
    try:
        rows = Preview.model_validate_json(body).model_dump()["participants"]
        if any((r["owner"], r["slot"]) != (s["owner"], s["slot"]) for r, s in zip(rows, sample)):
            raise ValueError
        result = compare_plans(rows)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, "Select valid times for the six sample participants") from exc

    def proposal(plan):
        return {"cycles": plan, "proposed_people": sum(map(len, plan))}

    return {"pairs_first": proposal(result.greedy), "best": proposal(result.exact)}
