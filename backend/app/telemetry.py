"""Correlate HTTP and planner timings using server-issued IDs and fixed operation names."""
import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)
logger = logging.getLogger("uvicorn.error.slot_exchange")


def emit(operation: str, start: float, status: int) -> None:
    logger.info(json.dumps({
        "trace_id": trace_id.get(), "operation": operation, "status": status,
        "elapsed_ms": round((perf_counter() - start) * 1000, 2),
    }, separators=(",", ":")))


@contextmanager
def planner_span():
    token = trace_id.set(trace_id.get() or uuid4().hex)
    start = perf_counter()
    status = 500
    try:
        yield
        status = 200
    finally:
        emit("planner.compute", start, status)
        trace_id.reset(token)


class TraceRequests:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        identifier = uuid4().hex
        token = trace_id.set(identifier)
        start = perf_counter()
        status = 500

        async def respond(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Trace-ID"] = identifier
            await send(message)

        try:
            await self.app(scope, receive, respond)
        finally:
            # Never log raw URLs, query strings, credentials, request bodies or error details.
            route = getattr(scope.get("route"), "name", "unmatched")
            emit("http." + route, start, status)
            trace_id.reset(token)
