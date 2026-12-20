import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

test("an offer stays in the timeline after its notice is read", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/account" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const interval = globalThis.setInterval
  t.mock.method(globalThis, "setInterval", (...args) => interval(...args).unref())
  const { screen, waitFor } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  const id = "00000000-0000-0000-0000-000000000042"
  const eventId = "00000000-0000-0000-0000-000000000021"
  let attempts = 0
  t.mock.method(globalThis, "fetch", async (path, options) => {
    if (path === "/api/auth/session") return Response.json({ subject: "student", can_create: false })
    if (path === "/api/rounds/activity/" + eventId + "/read") {
      assert.equal(options.method, "PUT")
      if (++attempts === 1) return new Response(null, { status: 503 })
      return new Response(null, { status: 204 })
    }
    assert.equal(path, "/api/rounds")
    return Response.json([{
      id, title: "Campus interviews", organizing: false, slot: "09:00", phase: "published",
      time_zone: "Asia/Kolkata", request_cutoff: "2030-01-01T09:00:00Z", proposal_expiry: "2030-01-01T10:00:00Z",
      exchange: { original: "09:00", offered: "10:30", state: "pending", decision: null, voted_at: null },
      activity: [
        { id: eventId, kind: "offered", occurred_at: "2030-01-01T09:01:00Z", unread: attempts < 2 },
        { id: "assigned", kind: "assigned", occurred_at: "2029-12-20T09:00:00Z", unread: false },
      ],
    }])
  })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  await screen.findByText("Unread updates (1)")
  assert.equal(screen.getByRole("link", { name: "Review offer" }).pathname, "/rounds/" + id)
  const mark = screen.getByRole("button", { name: "Mark as read" })
  await user.click(mark)
  await screen.findByText(/Couldn’t mark as read/)
  await user.click(mark)
  await waitFor(() => assert.ok(!screen.queryByText("Unread updates (1)")))
  assert.ok(screen.getByRole("link", { name: "Review offer" }))
  await user.click(screen.getByText("Round activity"))
  assert.deepEqual([...document.querySelectorAll(".timeline time")].map(time => time.dateTime),
    ["2030-01-01T09:01:00Z", "2029-12-20T09:00:00Z"])
  assert.equal(attempts, 2)
})
