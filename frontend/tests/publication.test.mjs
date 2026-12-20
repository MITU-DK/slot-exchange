import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { JSDOM } from "jsdom"

const path = "/rounds/00000000-0000-0000-0000-000000000001"

async function render(t, suffix, respond, sockets = []) {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), {
    url: "https://localhost" + path + suffix,
  })
  const { window } = dom
  window.WebSocket = class {
    constructor(url) {
      this.url = url.href
      sockets.push(this)
    }
    close() {}
    refresh() { this.onmessage({ data: "refresh" }) }
  }
  Object.assign(globalThis, {
    window, document: window.document, MutationObserver: window.MutationObserver,
  })
  t.after(() => window.close())
  t.mock.method(globalThis, "fetch", async (url, options) => {
    if (url === "/api/auth/session") return Response.json({ subject: "user" })
    return respond(url, options)
  })
  const { within } = await import("@testing-library/dom")
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}?view=${encodeURIComponent(t.name)}`)
  return within(document.body)
}

const progress = {
  title: "Placement interviews", participating: 6, publication_window: "ready",
  assignments: Array.from("ABCDEF", (owner, i) => ({ owner, slot: "S" + (i + 1) })),
  time_zone: "UTC", request_cutoff: "2030-01-01T09:00:00Z", proposal_expiry: "2030-01-01T10:00:00Z",
  phase: "open", exchanges: [], finalized: false,
}

test("organizer reloads a stale plan and publishes only the reviewed version", async t => {
  let version = 0
  const sockets = []
  let exchanges = []
  const screen = await render(t, "/manage", (url, options) => {
    if (url.endsWith("/status")) return Response.json({ ...progress, phase: exchanges.length ? "published" : "open", exchanges })
    assert.equal(options.method, "POST")
    if (url === "/api" + path + "/plan") {
      return Response.json({
        version: ++version, published: false, greedy_count: 2,
        greedy_slot_cycles: [["S1", "S2"]], slot_cycles: [["S1", "S3", "S4"], ["S2", "S5", "S6"]],
      })
    }
    assert.equal(url, "/api" + path + "/publish")
    assert.deepEqual(JSON.parse(options.body), { version })
    return version === 1 ? Response.json({ detail: "Stale plan" }, { status: 409 })
      : new Response(null, { status: 204 })
  }, sockets)
  ;(await screen.findByText("Freeze and preview")).click()
  await screen.findByText("S1 → S3 → S4 → S1")
  assert.ok(document.activeElement === screen.getByText("Review matches"))
  screen.getByText("Publish plan").click()
  await screen.findByText("Publish version 1?")
  assert.ok(document.activeElement === screen.getByText("Cancel"))
  screen.getByText("Compare offers by original slot (6 different)").click()
  const rows = screen.getAllByRole("row").slice(1).map(row => Array.from(row.cells, cell => cell.textContent))
  assert.deepEqual(rows[0], ["S1", "S2", "S3"])
  assert.deepEqual(rows[2], ["S3", "No offer", "S4"])
  assert.ok(screen.getByText("S1 → S2 → S1"))
  assert.ok(screen.getByText("The optimal plan reaches 4 more people."))
  screen.getByText("Cancel").click()
  const restored = await screen.findByText("Publish plan")
  assert.ok(document.activeElement === restored)
  screen.getByText("Publish plan").click()
  ;(await screen.findByText("Confirm publication")).click()
  await screen.findByText("Stale plan")
  assert.ok(screen.getByText("Publish plan").disabled)
  screen.getByText("Reload plan").click()
  await screen.findByText("Version 2 · Frozen")
  screen.getByText("Publish plan").click()
  ;(await screen.findByText("Confirm publication")).click()
  await screen.findByText("Version 2 · Published")
  assert.equal(screen.queryByText("Publish plan"), null)
  assert.equal(sockets[0].url, "wss://localhost/api" + path + "/events/status")
  exchanges = [{ number: 1, slots: ["S1", "S3", "S4"], responses: 3, state: "confirmed" }]
  sockets[0].refresh()
  await screen.findByText("Exchange 1 · confirmed")
})

test("published round replaces editing with the personal offer", async t => {
  let decision = null
  let confirmed = false
  const sockets = []
  const screen = await render(t, "", (url, options) => {
    if (url === "/api/proposals/proposal-1/votes") {
      assert.equal(options.method, "POST")
      assert.deepEqual(JSON.parse(options.body), { decision: "accept" })
      decision = "accept"
      return new Response(null, { status: 204 })
    }
    assert.equal(url, "/api" + path + "/me")
    return Response.json({
      times: {
        S1: { starts_at: "2030-01-02T11:00Z", ends_at: "2030-01-02T11:20Z" },
        S3: { starts_at: "2030-01-02T12:20Z", ends_at: "2030-01-02T12:40Z" },
      },
      published: true, slot: confirmed ? "S3" : "S1", time_zone: "UTC",
      offer: { proposal_id: "proposal-1", state: confirmed ? "confirmed" : "pending", decision, remaining: 2, offered_slot: "S3", expires_at: "2030-01-01T10:00:00Z" },
    })
  }, sockets)
  await screen.findByText("Proposed slot · S3")
  assert.ok(screen.getByText("Starts 1 hour 20 minutes later"))
  assert.ok(screen.getByText("Your current slot · S1"))
  assert.ok(screen.getByText(/Response deadline/))
  assert.equal(screen.queryByRole("checkbox"), null)
  screen.getByText("Decline exchange").click()
  await screen.findByText("Confirm decline")
  assert.equal(document.activeElement, screen.getByText("Decline this exchange?"))
  assert.equal(decision, null)
  screen.getByText("Cancel").click()
  await screen.findByText("Accept exchange")
  assert.equal(document.activeElement, screen.getByText("Decline exchange"))
  screen.getByText("Accept exchange").click()
  ;(await screen.findByText("Confirm acceptance")).click()
  await screen.findByText(/Waiting for 2 more responses/)
  assert.equal(screen.queryByText("Decline exchange"), null)
  assert.ok(screen.getByText("Your current slot · S1"))
  assert.equal(sockets[0].url, "wss://localhost/api" + path + "/events/me")
  sockets[0].onclose({ code: 1006 })
  await screen.findByText(/Reconnecting/)
  confirmed = true
  const { waitFor } = await import("@testing-library/dom")
  await waitFor(() => assert.equal(sockets.length, 2), { timeout: 2500 })
  sockets[1].refresh()
  await screen.findByText("Your current slot · S3")
  assert.ok(screen.getByText(/Exchange confirmed/))
  assert.equal(screen.queryByText(/Proposed slot/), null)
})

for (const state of ["expired", "declined", "invalidated"]) {
  test(`a ${state} proposal cannot be acted on`, async t => {
    const screen = await render(t, "", () => Response.json({
      title: "Campus interviews", published: true, slot: "S1", time_zone: "UTC",
      offer: { proposal_id: "old", state, offered_slot: "S2", decision: null, remaining: 1 },
    }))
    await screen.findByText("Your current slot · S1")
    assert.ok(screen.getByText("Campus interviews"))
    assert.equal(screen.queryByText(/Proposed slot/), null)
    assert.equal(screen.queryByText("Accept exchange"), null)
    assert.equal(screen.queryByText("Decline exchange"), null)
  })
}

test("server opens and closes the review window, including a frozen empty round", async t => {
  let windowState = "collecting"
  const sockets = []
  const screen = await render(t, "/manage", url => {
    if (url.endsWith("/status")) return Response.json({
      ...progress, publication_window: windowState, phase: windowState === "collecting" ? "open" : "frozen",
    })
    assert.equal(url, "/api" + path + "/plan")
    return Response.json({ version: 4, published: false, greedy_count: 0, greedy_slot_cycles: null, slot_cycles: [] })
  }, sockets)
  await screen.findByText(/Participants can still edit/)
  assert.ok(!screen.queryByText("Freeze and preview"))
  windowState = "ready"
  sockets[0].refresh()
  ;(await screen.findByText("Review frozen plan")).click()
  await screen.findByText("No exchanges are possible.")
  assert.ok(screen.getByText(/Only the pairs-first count/))
  screen.getByText("Publish plan").click()
  await screen.findByText(/without issuing offers/)
  windowState = "expired"
  sockets[0].refresh()
  await screen.findByText(/publication window has closed/)
  assert.ok(!screen.queryByText("Confirm publication"))
})

test("organizer sees responses before confirmation and can export only the final assignments", async t => {
  const sockets = []
  const exchanges = [
    { number: 1, state: "pending", responses: 0, slots: ["09:00", "10:00", "11:00"] },
    { number: 2, state: "declined", responses: 1, slots: ["09:30", "10:30"] },
  ]
  let finalized = false
  let downloaded = false
  const screen = await render(t, "/manage", url => {
    if (url.endsWith("/status")) return Response.json({ ...progress, phase: "published", exchanges, finalized })
    assert.equal(url, "/api" + path + "/schedule.csv")
    downloaded = true
    return Response.json({ detail: "Download unavailable" }, { status: 503 })
  }, sockets)
  await screen.findByText("Waiting for 3 more responses.")
  const { fireEvent } = await import("@testing-library/dom")
  fireEvent.change(screen.getByLabelText("Sort exchanges"), { target: { value: "state" } })
  assert.equal(screen.getAllByText(/^Exchange [12] ·/)[0].textContent, "Exchange 2 · declined")
  const search = screen.getByLabelText("Find exchange")
  fireEvent.change(search, { target: { value: "09:30" } })
  assert.equal(screen.queryByText("Exchange 1 · pending"), null)
  assert.ok(screen.getByText("Waiting for 3 more responses."))
  fireEvent.change(search, { target: { value: "" } })
  screen.getByText("Pending (1)").click()
  const { waitFor } = await import("@testing-library/dom")
  await waitFor(() => assert.equal(screen.queryByText("Exchange 2 · declined"), null))
  assert.ok(screen.getByText("Exchange 1 · pending"))
  exchanges[0].responses = 2
  sockets[0].refresh()
  await screen.findByText("Waiting for 1 more response.")
  assert.ok(!screen.queryByText("Download final CSV"))
  exchanges[0].responses = 3
  exchanges[0].state = "confirmed"
  finalized = true
  sockets[0].refresh()
  await screen.findByText("3 of 6 participants changed slots.")
  assert.ok(screen.getByText("Exchange 2 · declined"))
  assert.ok(!downloaded)
  screen.getByText("Download final CSV").click()
  await screen.findByText("Download unavailable")
  assert.ok(downloaded)
})

test("organizer can find a current assignment by roster ID or slot", async t => {
  const screen = await render(t, "/manage", () => Response.json(progress))
  const { fireEvent } = await import("@testing-library/dom")
  ;(await screen.findByText("View roster (6)")).click()
  fireEvent.change(screen.getByLabelText("Sort roster"), { target: { value: "slot-desc" } })
  assert.equal(screen.getAllByText(/^S[1-6]$/)[0].textContent, "S6")
  const search = screen.getByRole("searchbox")
  fireEvent.change(search, { target: { value: " s2 " } })
  await screen.findByText("B")
  assert.equal(screen.queryByText("A"), null)
  fireEvent.change(search, { target: { value: "f" } })
  await screen.findByText("S6")
  assert.equal(screen.queryByText("S2"), null)
  fireEvent.change(search, { target: { value: "unknown" } })
  await screen.findByText("No matching assignments.")
})

test("organizer can back out, then cancel a frozen round once", async t => {
  let cancelled = false
  const screen = await render(t, "/manage", (url, options) => {
    if (url.endsWith("/status")) return Response.json({
      ...progress, phase: cancelled ? "cancelled" : "frozen",
    })
    assert.equal(url, "/api" + path + "/cancel")
    assert.equal(options.method, "POST")
    assert.equal(cancelled, false)
    cancelled = true
    return new Response(null, { status: 204 })
  })
  ;(await screen.findByText("Cancel round")).click()
  const keep = await screen.findByText("Keep round")
  assert.ok(document.activeElement === keep)
  keep.click()
  await screen.findByText("Review frozen plan")
  assert.equal(cancelled, false)
  assert.ok(document.activeElement === screen.getByText("Cancel round"))
  screen.getByText("Cancel round").click()
  ;(await screen.findByText("Confirm cancellation")).click()
  await screen.findByText("Round cancelled")
  assert.ok(cancelled)
  assert.ok(!screen.queryByText("Copy link"))
  assert.ok(!screen.queryByText("Review frozen plan"))
  assert.ok(screen.getByText("View roster (6)"))
})

test("a cancelled round replaces an open participant form on live refresh", async t => {
  const sockets = []
  let cancelled = false
  const screen = await render(t, "", () => Response.json({
    ...progress, cancelled, published: false, slot: "S1", available: ["S2"], accepts: [], editable: !cancelled,
  }), sockets)
  await screen.findByText("Save choices")
  cancelled = true
  sockets[0].refresh()
  await screen.findByText(/organizer cancelled this round/)
  assert.ok(screen.getByText("Your current slot · S1"))
  assert.ok(!screen.queryByText("Save choices"))
  assert.ok(!screen.queryByText(/Waiting for the organizer/))
})


test("timed options are chronological and bulk choices skip conflicting slots", async t => {
  let saved
  const screen = await render(t, "", (url, options) => {
    if (options.method === "PUT") {
      saved = JSON.parse(options.body)
      return new Response(null, { status: 204 })
    }
    return Response.json({
      title: "Lab", slot: "Current", editable: true, time_zone: "UTC",
      request_cutoff: "2030-01-01T09:00Z", accepts: [], conflicts: ["B"],
      available: ["C", "B", "A", "Untimed"],
      times: Object.fromEntries(["A", "B", "C"].map((name, i) => [name, {
        starts_at: "2030-01-02T" + (10 + i) + ":00Z", ends_at: "2030-01-02T" + (10 + i) + ":30Z",
      }])),
    })
  })
  const boxes = await screen.findAllByRole("checkbox")
  assert.deepEqual(boxes.map(box => box.labels[0].textContent[0]), ["A", "B", "C", "U"])
  assert.ok(boxes[1].disabled)
  screen.getByText("Select all").click()
  await screen.findByText(/3 selected/)
  screen.getByText("Save choices").click()
  await screen.findByText("Choices saved.")
  assert.deepEqual(saved.accepts, ["A", "C", "Untimed"])
})

test("an unfinished plan reports its remaining coverage bound without claiming optimality", async t => {
  const screen = await render(t, "/manage", url => Response.json(url.endsWith("/status") ? progress : {
    version: 1, published: false, greedy_count: 2, greedy_slot_cycles: [["S1", "S2"]],
    slot_cycles: [["S1", "S2", "S3"]], upper_bound: 6, stop: "node_limit",
  }))
  ;(await screen.findByText("Freeze and preview")).click()
  await screen.findByText(/At most 3 more people could receive an offer/)
  assert.ok(!screen.queryByText(/optimal/i))
})

test("a successful vote remains locked while the refreshed offer is unavailable", async t => {
  let votes = 0
  let offline = false
  const screen = await render(t, "", url => {
    if (url.endsWith("/votes")) {
      votes++
      offline = true
      return new Response(null, { status: 204 })
    }
    if (offline) throw new TypeError("Network unavailable")
    return Response.json({
      title: "Lab", slot: "S1", published: true, time_zone: "UTC",
      offer: { proposal_id: "proposal-1", offered_slot: "S3", expires_at: "2035-01-01T10:00Z",
        state: "pending", decision: votes ? "accept" : null, remaining: 1 },
    })
  })
  ;(await screen.findByText("Accept exchange")).click()
  ;(await screen.findByText("Confirm acceptance")).click()
  await screen.findByText(/Response sent/)
  assert.equal(screen.queryByText("Confirm acceptance"), null)
  assert.equal(screen.queryByText("Decline exchange"), null)
  offline = false
  screen.getByText("Refresh status").click()
  await screen.findByText(/Waiting for 1 more response/)
  assert.equal(votes, 1)
})
