import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { JSDOM } from "jsdom"

async function open(t, url, handler) {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url })
  const { window } = dom
  window.WebSocket = class { close() {} }
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const interval = globalThis.setInterval
  t.mock.method(globalThis, "setInterval", (...args) => interval(...args).unref())
  const timeout = globalThis.setTimeout
  t.mock.method(globalThis, "setTimeout", (fn, ms, ...args) => {
    const timer = timeout(fn, ms, ...args)
    return ms >= 60000 ? timer.unref() : timer
  })
  const calls = []
  t.mock.method(globalThis, "fetch", async (path, options = {}) => {
    calls.push({ path, method: options.method ?? "GET", body: options.body && JSON.parse(options.body) })
    return handler(path, options)
  })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  const { screen } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  return { screen, user: userEvent.setup({ document }), calls }
}

test("an organizer makes a join link for one seat and can copy it", async t => {
  const id = "00000000-0000-0000-0000-0000000000dd"
  const { screen, user, calls } = await open(t, "https://localhost/rounds/" + id + "/manage", path => {
    if (path === "/api/auth/session") return Response.json({ subject: "club", can_create: true })
    if (path === "/api/rounds/" + id + "/status") return Response.json({
      title: "Placement", phase: "open", publication_window: "collecting", participating: 0,
      projected_people: 0, projected_upper_bound: 0, time_zone: "UTC",
      assignments: [{ slot: "S1", owner: "seat-1" }, { slot: "S2", owner: "seat-2" }],
      request_cutoff: "2035-06-01T09:00Z", proposal_expiry: "2035-06-01T12:00Z", exchanges: [], finalized: false,
    })
    if (path === "/api/rounds/" + id + "/join-links") return Response.json({ owner: "seat-2", code: "abc123" }, { status: 201 })
    return Response.json([])
  })
  await user.type(await screen.findByLabelText("Seat"), "seat-2")
  await user.click(screen.getByRole("button", { name: "Make join link" }))
  const link = await screen.findByLabelText("Join link for seat-2")
  assert.equal(link.value, "https://localhost/join#abc123")
  assert.deepEqual(calls.find(call => call.path.endsWith("/join-links")).body, { owner: "seat-2" })
})
