import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

test("Google callback opens the account, then refresh finds a dual-role invitation", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/account" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const { screen, waitFor } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  const messages = []
  let channel
  window.BroadcastChannel = class {
    constructor(name) {
      assert.equal(name, "slot-session")
      channel = this
    }
    postMessage(message) { messages.push(message) }
    close() {}
  }
  let authenticated = false
  let invited = false
  let callback
  const id = "00000000-0000-0000-0000-000000000042"
  window.google = { accounts: { id: {
    initialize(config) {
      assert.equal(config.client_id, "example")
      assert.equal(config.nonce, "test-nonce")
      callback = config.callback
    },
    renderButton(element) { element.textContent = "Test provider" },
  } } }
  t.mock.method(globalThis, "fetch", async (path, options) => {
    if (path === "/api/auth/session") return Response.json(authenticated
      ? { subject: "student-42", can_create: true } : { client_id: "example", nonce: "test-nonce" })
    if (path === "/api/auth/google") {
      assert.equal(options.method, "POST")
      assert.equal(options.headers["X-Login-Nonce"], "test-nonce")
      assert.deepEqual(JSON.parse(options.body), { credential: "sample" })
      authenticated = true
      return new Response(null, { status: 204 })
    }
    assert.equal(path, "/api/rounds")
    assert.ok(authenticated)
    return Response.json(invited ? [{
      id, title: "Placement", organizing: true, slot: "S1", phase: "open", time_zone: "UTC",
      request_cutoff: "2030-01-01T09:00:00Z", proposal_expiry: "2030-01-01T10:00:00Z",
    }, {
      id: "00000000-0000-0000-0000-000000000002", title: "January interviews",
      organizing: false, phase: "published", slot: "11:30", time_zone: "UTC",
      proposal_expiry: "2026-01-15T12:00:00Z",
      exchange: { original: "09:00", offered: "11:30", state: "confirmed", decision: "accept",
        voted_at: "2026-01-14T08:00:00Z" },
    }] : [])
  })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  await waitFor(() => assert.ok(document.querySelector('script[src="https://accounts.google.com/gsi/client"]')))
  document.querySelector('script[src="https://accounts.google.com/gsi/client"]').onload()
  await callback({ credential: "sample" })
  await screen.findByText("No rounds yet")
  assert.equal(screen.getByRole("link", { name: "New round" }).pathname, "/rounds/new")
  await user.click(screen.getByRole("button", { name: "Copy ID" }))
  await screen.findByText("Roster ID copied.")
  assert.equal(await window.navigator.clipboard.readText(), "student-42")
  invited = true
  await user.click(screen.getByRole("button", { name: "Refresh" }))
  assert.equal((await screen.findByRole("link", { name: "Manage round" })).pathname, "/rounds/" + id + "/manage")
  await user.click(screen.getByRole("button", { name: "History (1)" }))
  assert.ok(screen.getByText("Exchange confirmed"))
  assert.ok(screen.getByText(/Original · 09:00.*Offered · 11:30/))
  assert.ok(screen.getByText(/You accepted/))
  assert.ok(!screen.queryByText(/Placement/))
  await user.click(screen.getByRole("button", { name: "Organizing (1)" }))
  assert.equal(screen.getByRole("link", { name: "View slot" }).pathname, "/rounds/" + id)
  assert.deepEqual(messages, ["changed"])
  authenticated = false
  channel.onmessage({ data: "changed" })
  await screen.findByRole("heading", { name: "Sign in to Slot Exchange" })
  assert.equal(screen.queryByRole("link", { name: "View slot" }), null)
  assert.equal(screen.queryByRole("button", { name: "Sign out" }), null)
  assert.deepEqual(messages, ["changed"])
})
