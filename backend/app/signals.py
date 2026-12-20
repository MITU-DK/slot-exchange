"""One PostgreSQL listener per API process. Events only invalidate cached views."""
import asyncio
import logging
import os
from collections import defaultdict
from contextlib import asynccontextmanager, suppress
from hashlib import sha256

import psycopg
from sqlalchemy.engine import make_url


def topics(owner: str, rid: str | None, personal: bool) -> set[str]:
    key = sha256(owner.encode()).hexdigest()
    if not rid:
        return {"inbox-" + key}
    return {rid, "person-" + key, "waiting-" + rid} if personal else {rid, "status-" + rid}


class Signals:
    def __init__(self):
        self.views = defaultdict(set)
        self.connected = False

    def wake(self, topic):
        groups = self.views.values() if topic == "access" else [self.views.get(topic, ())]
        for group in groups:
            for event in group:
                event.set()

    async def listen(self, url):
        dsn = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    dsn, autocommit=True, connect_timeout=3, keepalives_idle=15,
                    keepalives_interval=5, keepalives_count=3,
                ) as conn:
                    await conn.execute("LISTEN slot_changes")
                    self.connected = True
                    self.wake("access")  # reconcile anything missed during reconnect
                    async for message in conn.notifies():
                        self.wake(message.payload)
            except psycopg.Error:
                logging.warning("Live listener unavailable, retrying")
            finally:
                self.connected = False
                self.wake("access")
            await asyncio.sleep(2)


signals = Signals()


@asynccontextmanager
async def lifespan(app):
    url = os.getenv("DATABASE_URL")
    task = asyncio.create_task(signals.listen(url)) if url else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
