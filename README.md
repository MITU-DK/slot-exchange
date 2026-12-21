# Slot Exchange

**A campus scheduling app for trading assigned time slots by mutual agreement.** Students privately choose which interview, lab, viva or presentation times they can attend. When two students cannot trade directly, a three-person rotation can still give everyone a time they chose.

**Live rounds support up to 200 participants. Exact what-if comparisons support up to 18.** Larger rounds use bounded search and report an upper bound on coverage.

**Live:** [slotexchange.duckdns.org](https://slotexchange.duckdns.org). The [demo](https://slotexchange.duckdns.org/demo) needs no sign-in. After signing in with Google, **Try a live sample round** lets anyone run a full exchange on synthetic data. Creating real rounds needs an organizer the server allows.

[Quick start](#quick-start) · [Matching](#how-matching-works) · [Architecture](#architecture) · [API](#api-example) · [Deploy](#deploy) · [Tests and benchmarks](#tests-and-benchmarks)

![An organizer compares two plans and edits a preference. A student accepts a 10 AM offer and keeps 9 AM until everyone agrees.](assets/slot-exchange.gif)

*Local demo with six synthetic students. The organizer view runs the matching engine. The student view simulates the other votes.*

## What happens in a round

1. **Create a round.** The organizer imports a CSV or Excel roster, sets two deadlines and chooses a matching priority. Before the round freezes, the organizer can make a single-use join link for each seat, so a student claims their own slot by signing in.
2. **Collect preferences.** Students can rank acceptable times, request direct swaps only or opt out. In team rounds, teammates move together.
3. **Review and publish.** The organizer traces proposed moves, compares them with a pairs-first plan and obtains faculty approval when required.
4. **Confirm each exchange.** Slots change only if the whole group accepts before the deadline. A decline or timeout preserves the original assignments. A waitlist replacement requires a fresh vote.

## Quick start

Use Linux, Docker with Compose v2, OpenSSL and a free port 8443. Docker builds the frontend and backend and runs the database migrations. The demos need no Google account.

```sh
git clone https://github.com/MITU-DK/slot-exchange.git
cd slot-exchange
sh deploy/setup-local.sh
docker compose up -d --build --wait --wait-timeout 180
curl --cacert local-data/tls/localhost.crt https://localhost:8443/api/ready
```

A fresh installation returns `{"status":"ready","authentication":"demo"}`. The browser may warn about the self-signed localhost certificate.

| Open locally | Try this |
| --- | --- |
| [Organizer demo](https://localhost:8443/demo) | Clear D’s choice of S1. The best plan drops from six offers to three. Reset the sample to restore both rotations. |
| [Student demo](https://localhost:8443/demo/participant) | Choose 10:00, accept the offer and simulate a decline. Repeat with everyone accepting and watch the original 09:00 assignment change. |

Stop with `docker compose down`. The named PostgreSQL volume preserves saved rounds.

<details>
<summary>Configure signed-in rounds and troubleshoot startup</summary>

The setup script creates a local `.env` on first run. Preserve the generated session secret and database password. Keep the file and `local-data/` private.

| Setting | Purpose |
| --- | --- |
| `GOOGLE_CLIENT_ID` | Google web client ID with `https://localhost:8443` registered as an authorized JavaScript origin. |
| `ORGANIZER_SUBJECTS` | Comma-separated Google subject IDs allowed to create independent rounds. Copy the roster ID from [Account](https://localhost:8443/account/profile) after signing in. |
| `AUTH_MODE` | The default `auto` enables sign-in when a client ID is present. Set `google` to require configuration at startup. |
| `SLOT_PORT` | Override the default HTTPS port. Update the links and authorized origin to match. |

After changing sign-in settings, run `docker compose up -d --wait` to apply the changes. If startup fails, inspect `docker compose ps -a` and `docker compose logs --tail=60 migrate api worker`. The migration container should exit successfully before the API and worker start.

</details>

## How matching works

Each student is a vertex. An edge A → C means A accepts C’s current slot. A cycle gives every member a slot they selected. The planner picks disjoint cycles so nobody receives two offers in the same plan.

In the [six-person example](examples/round.json), pairing A with B looks useful, but it blocks two independent rotations.

| Strategy | Proposed exchanges | Students with offers |
| --- | --- | ---: |
| Pairs first | A → B → A | 2 of 6 |
| Exact search | A → C → D → A and B → E → F → B | 6 of 6 |

If D declines, A, C and D keep their slots. B, E and F can still complete their rotation. The [expected assignments](examples/expected.json) show both outcomes.

**Coverage comes first.** For equally large plans, organizers can ignore rankings, minimize total rank or improve the worst rank first. The last two policies can disagree. For four offers, ranks `[1, 1, 1, 4]` have the lower total, while `[2, 2, 2, 2]` give everyone a top-two choice.

| Roster size | Method | Guarantee |
| --- | --- | --- |
| 2–18 | [Exact bitmask dynamic programming](backend/app/planner.py) reuses solutions for subsets of remaining participants. | Finds the best plan under the selected priority. The [what-if simulator](backend/app/simulation.py) stops at 18. |
| 19–200 | [Bounded search](backend/app/bounded.py) limits candidate generation, search nodes and time. | Returns a feasible plan and an upper bound on coverage. The UI calls a plan optimal only when the solver proves it. |

For example, 173 offers with an upper bound of 176 means **at most three more people** could receive an offer. The bound alone cannot tell us whether a better plan exists.

## Architecture

![React connects through Nginx to FastAPI. The API and worker share the Python matching engine and PostgreSQL.](assets/architecture.svg)

| Layer | Implementation |
| --- | --- |
| [Web client](frontend/src) | React 19, TypeScript, Vite and TanStack Query |
| [API and worker](backend/app) | Python 3.12, FastAPI, SQLAlchemy and Psycopg |
| [Storage and migrations](backend/migrations) | PostgreSQL 16 and Alembic |
| [Runtime](compose.yaml) | Docker Compose and Nginx for HTTPS and WebSockets. The API runs two uvicorn workers on uvloop and httptools. |

### Correctness under concurrency

- **A plan can go stale while the solver runs.** [Publication](backend/app/publication.py) computes outside the round lock, then checks the version and inputs before saving. A stale result cannot overwrite a newer round.
- **Students can save at the same time.** Saving choices takes a shared lock on the round and an exclusive lock on the student's own seat, so 200 students do not queue behind each other. A freeze waits for saves that are running, and a save that arrives after the freeze is refused. The database [pool](backend/app/preferences.py) is split between workers so together they stay under PostgreSQL's default limit of 100 connections.
- **The final vote can race with expiry.** Each [vote](backend/app/votes.py) uses a short transaction. The database checks the deadline and ownership before rotating the entire group atomically. No lock stays open while students decide.
- **An open screen needs fresh data.** PostgreSQL [LISTEN/NOTIFY](backend/app/signals.py) wakes the relevant [WebSocket connections](backend/app/live.py). The API reloads authorized views. Polling takes over if the listener disconnects.

### Access and privacy

[Sign-in](backend/app/auth.py) verifies Google credentials and uses signed, secure, HTTP-only session cookies. Students see their own preferences and offers. [Organization roles and section delegates](backend/app/organizations.py) limit management access. [Semester reports](backend/app/analytics.py) suppress small groups to reduce disclosure risk.

## API example

With the stack running, compare both strategies without creating a round or saving any assignments.

```sh
curl -fsS --cacert local-data/tls/localhost.crt https://localhost:8443/preview \
  -H 'Content-Type: application/json' --data-binary @examples/round.json
```

```json
{
  "pairs_first": { "cycles": [["A", "B"]], "proposed_people": 2 },
  "best": { "cycles": [["A", "C", "D"], ["B", "E", "F"]], "proposed_people": 6 }
}
```

<details>
<summary>Campus integrations and retry behavior</summary>

The [versioned campus API](backend/app/integrations.py) uses expiring, revocable bearer keys. Each key has one permission.

| Endpoint | Required permission |
| --- | --- |
| `GET /api/v1/rounds` | `rounds:read` |
| `GET /api/v1/reports` | `reports:read` |
| `PUT /api/v1/rosters/{external_id}` | `rosters:write` |

Use one stable UUID per campus event. Retrying the same roster returns the original round ID. Reusing the UUID with changed data returns HTTP 409. The [example client](examples/campus_client.py) demonstrates authenticated reads and webhook verification. See the [local OpenAPI schema](https://localhost:8443/api/openapi.json) for request and response models.

</details>

## Deploy

The live site runs on one small AWS server, next to another project. That server's Caddy gets the HTTPS certificate and forwards to this stack's Nginx over a shared Docker network. [`deploy/aws/`](deploy/aws) holds what that needs:

| File | Purpose |
| --- | --- |
| [`compose.yaml`](deploy/aws/compose.yaml) | Restart policies, and the shared network, on top of the main compose file. |
| [`caddy-site.conf`](deploy/aws/caddy-site.conf) | The Caddy site block. It restores the visitor's `Host` header, because the WebSocket origin check compares it with `Origin`. |
| [`backup.sh`](deploy/aws/backup.sh) | A checked `pg_dump` that keeps the newest 14 copies. |
| [`update.sh`](deploy/aws/update.sh) | Backup, pull, build, migrate, restart, then wait for `/api/ready`. |

With one API process, the whole stack used about 260 MB of memory on a laptop with an empty database, idle and after 400 requests. The API now starts two workers by default, and memory has not been measured again. That is not a production load test.

## Tests and benchmarks

**200 idle inbox connections, 6.1 seconds per mode.** In a local PostgreSQL test, polling issued about 530 inbox revision queries (528 and 533 in two runs). LISTEN/NOTIFY issued zero after connection setup. Updating one inbox then triggered one revision query. This test measures idle database reads.

| Scenario | What the test verifies |
| --- | --- |
| [Two tabs submit the final vote](backend/integration/test_concurrent_votes.py) | Retrying cannot apply the same rotation twice. A timely final vote can complete while the expiry worker runs. |
| [200 students save at once](backend/integration/test_deadline_rush.py) | All 200 requests succeed despite a simulated organizer action holding the round lock for four seconds. |
| [Server stops during voting](backend/integration/test_scale_live.py) | After restart, retries and a waitlist replacement, 200 slots remain distinct. The test checks 99 confirmed groups and one declined proposal. |

**Load test, one 200-student round.** 200 simulated students save choices at once, then vote at once, with k6 against the real API and PostgreSQL. Every run finished with no failed request, all 200 students on a new distinct slot and 100 confirmed groups. Medians of three runs:

| At the same moment | One process, before the lock and server changes | Two workers, now |
| --- | --- | --- |
| 200 students save choices | 52 req/s, p95 3.65 s | 185 req/s, p95 1.01 s |
| 200 students cast the final vote | 183 req/s, p95 1.04 s | 269 req/s, p95 0.68 s |
| 200 students open their own page | 221 req/s, p95 0.99 s | 409 req/s, p95 0.60 s |

Planning a 200-seat round took about 55 ms and publishing about 45 ms. Voting is limited by one lock per round on purpose: it makes a whole exchange commit all or nothing. This was measured on one Linux laptop with a PostgreSQL container, plain HTTP and synthetic data. The load scripts are not part of this repository.

**Matching quality.** On 600 random rosters of 12 and 18 people, the exact planner gave offers to 6% to 34% more students than a greedy plan, depending on how choices were spread.

Run the [release checks](deploy/verify.sh) with Node.js 24 and Docker. They create a disposable Compose project for PostgreSQL integration tests, Playwright browser flows and backup recovery. The [CI workflow](.github/workflows/ci.yml) also runs backend and frontend tests.

```sh
npm ci --prefix frontend
(cd frontend && npx playwright install chromium)
bash deploy/verify.sh
```

<details>
<summary>Reproduce the matching benchmark</summary>

The CI workflow uses Python 3.12. Run from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements-test.txt
python -m backend.benchmark --bounded --seed 42 --repeats 3
```

In a local Linux x86-64 run with Python 3.11.5, the offline bounded solver matched exact coverage on all 16 cases, including the sample and generated rosters of 6, 12 and 18 participants. The [benchmark](backend/benchmark.py) reports coverage, timing, search termination and the gap to the exact result. This comparison covers individual rosters small enough for an exact reference. It gives no optimality guarantee at 200.

</details>

**Validation scope.** These tests use synthetic data. The limit applies to one round of 200 participants. Production throughput and campus adoption remain unmeasured.

<details>
<summary>Design references</summary>

The [NUS CourseReg workflow](https://www.nus.edu.sg/CourseReg/using_coursereg_non_graduate.html) illustrates academic scheduling. [Unclassed](https://github.com/Nucleo-Estudantes-Informatica-ISEP/unclassed) informed the early design.

</details>
