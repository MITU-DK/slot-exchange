import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

test("week boundaries follow local midnight across the spring clock change", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/account" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const interval = globalThis.setInterval
  t.mock.method(globalThis, "setInterval", (...args) => interval(...args).unref())
  const { within } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  function event(id, starts_at, ends_at, phase = "published") {
    return {
      id, title: id, slot: "S1", time_zone: "America/New_York", starts_at, ends_at, phase,
      request_cutoff: "2040-01-01T09:00Z", proposal_expiry: "2040-01-01T10:00Z",
    }
  }
  t.mock.method(globalThis, "fetch", async path => path === "/api/auth/session"
    ? Response.json({ subject: "student", can_create: false }) : Response.json([
      event("Sunday", "2040-03-12T03:00Z", "2040-03-12T04:00Z"),
      event("Monday", "2040-03-12T04:00Z", "2040-03-12T05:00Z"),
      event("Cancelled", "2040-03-12T03:00Z", "2040-03-12T04:00Z", "cancelled"),
    ]))
  await import("../dist" + document.querySelector('script[type="module"]').getAttribute("src"))
  const agenda = within(await within(document.body).findByRole("region", { name: "My timetable" }))
  await user.selectOptions(agenda.getByLabelText("Timetable time zone"), "America/New_York")
  assert.deepEqual(agenda.getAllByRole("link").map(a => a.textContent), ["Sunday"])
  await user.click(agenda.getByLabelText("Next week"))
  assert.deepEqual(agenda.getAllByRole("link").map(a => a.textContent), ["Monday"])
})
