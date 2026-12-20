from .signals import lifespan
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as PoolTimeout
from pydantic import BaseModel

from . import analytics, auth, calendar, health, history, integrations, invitations, jobs, live, market, organizations, preferences, publication, join, readiness, sample, simulation, spreadsheet, templates, votes, waitlist, webhooks
from .planner import Plan, compare_plans
from .rounds import Participant
from .telemetry import TraceRequests

app = FastAPI(title="Slot Exchange", lifespan=lifespan)
app.add_middleware(TraceRequests)


@app.exception_handler(PoolTimeout)
def database_busy(request: Request, error: PoolTimeout) -> JSONResponse:
    # Every connection stayed busy for the pool timeout. The request changed nothing, so retry is safe.
    return JSONResponse({"detail": "The service is busy. Try again in a few seconds."}, status_code=503,
                        headers={"Retry-After": "2"})


app.include_router(health.router)
app.include_router(analytics.router)
app.include_router(integrations.router)
app.include_router(webhooks.router)
app.include_router(readiness.router)
app.include_router(jobs.router)
app.include_router(simulation.router)
app.include_router(auth.router)
app.include_router(calendar.router)
app.include_router(organizations.router)
app.include_router(templates.router)
app.include_router(spreadsheet.router)
app.include_router(history.router)
app.include_router(invitations.router)
app.include_router(sample.router)
app.include_router(join.router)
app.include_router(preferences.router)
app.include_router(publication.router)
app.include_router(votes.router)
app.include_router(waitlist.router)
app.include_router(live.router)
app.include_router(market.router)


class PreviewRequest(BaseModel):
    participants: list[Participant]


class Proposal(BaseModel):
    cycles: Plan
    proposed_people: int


class Preview(BaseModel):
    pairs_first: Proposal
    best: Proposal


def _proposal(plan: Plan) -> Proposal:
    return Proposal(cycles=plan, proposed_people=sum(map(len, plan)))


@app.get("/v1/sandbox", tags=["Campus API"])
def reset_sandbox() -> PreviewRequest:
    """Return a fresh copy of the six-person sample. No student data is stored."""
    return PreviewRequest.model_validate_json((Path(__file__).parents[2] / "examples/round.json").read_bytes())


@app.post("/v1/sandbox/preview", tags=["Campus API"])
@app.post("/preview")
def preview(request: PreviewRequest) -> Preview:
    """Compare exchanges for a synthetic round without saving assignments."""
    try:
        plans = compare_plans(request.participants)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return Preview(pairs_first=_proposal(plans.greedy), best=_proposal(plans.exact))
