import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { JSDOM } from "jsdom"

test("participant submits only choices, can opt out and sees cutoff errors", async t => {
  const id = "00000000-0000-0000-0000-000000000001"
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), {
    url: "https://localhost/rounds/" + id,
  })
  const { window } = dom
  let socket
  window.WebSocket = class {
    constructor() { socket = this }
    close() {}
  }
  Object.assign(globalThis, {
    window, document: window.document, MutationObserver: window.MutationObserver,
  })
  t.after(() => window.close())
  const { screen } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  const writes = []
  let closed = false
  let offline = false
  let expired = false
  let accepts = ["S2"]
  t.mock.method(globalThis, "fetch", async (path, options) => {
    if (path === "/api/auth/session") return Response.json(expired
      ? { client_id: "example", nonce: "fresh" } : { subject: "A" })
    if (expired) return Response.json({ detail: "Sign in" }, { status: 401 })
    if (offline) throw new TypeError("Network unavailable")
    if (options.method === "PUT") {
      assert.equal(path, "/api/rounds/" + id + "/me/preferences")
      writes.push(JSON.parse(options.body))
      return closed ? Response.json({ detail: "Preference changes are closed." }, { status: 409 })
        : new Response(null, { status: 204 })
    }
    assert.equal(path, "/api/rounds/" + id + "/me")
    return Response.json({
      title: "Campus interviews", slot: "S1", available: ["S2", "S3"], accepts,
      request_cutoff: "2030-01-01T09:00:00Z", time_zone: "Asia/Kolkata", editable: !closed,
    })
  })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  await screen.findByText(/Your current slot · S1/)
  assert.equal(screen.getAllByRole("checkbox").length, 2)
  assert.ok(screen.getByLabelText("S2").checked)
  accepts = []
  socket.onmessage({ data: "refresh" })
  const { waitFor } = await import("@testing-library/dom")
  await waitFor(() => assert.equal(screen.getByLabelText("S2").checked, false))
  await user.click(screen.getByLabelText("S2"))
  await user.click(screen.getByText("Undo changes"))
  assert.ok(!screen.getByLabelText("S2").checked)
  await user.click(screen.getByLabelText("S2"))
  await user.click(screen.getByLabelText("S3"))
  offline = true
  socket.onmessage({ data: "refresh" })
  await screen.findByText(/Showing the last known status/)
  assert.ok(screen.getAllByRole("checkbox").every(box => box.checked))
  await user.click(screen.getByText("Save choices"))
  await screen.findByText("Network unavailable")
  assert.ok(screen.getAllByRole("checkbox").every(box => box.checked))
  offline = false
  await user.click(screen.getByText("Retry"))
  await waitFor(() => assert.ok(!screen.queryByText(/Showing the last known status/)))
  await user.click(screen.getByText("Save choices"))
  await screen.findByText("Choices saved.")
  await user.click(screen.getByText("Opt out"))
  await screen.findByText("You opted out.")
  assert.deepEqual(writes, [{ accepts: ["S2", "S3"] }, { accepts: [] }])
  await waitFor(() => assert.ok(screen.getAllByRole("checkbox").every(box => !box.checked)))
  closed = true
  await user.click(screen.getByLabelText("S2"))
  await user.click(screen.getByText("Save choices"))
  await screen.findByText("Your unsaved edits were excluded.")
  assert.equal(screen.queryByText("Save choices"), null)
  assert.equal(screen.queryByRole("checkbox"), null)
  expired = true
  socket.onmessage({ data: "refresh" })
  await screen.findByRole("heading", { name: "Open your round" })
  assert.equal(screen.queryByText("Your current slot · S1"), null)
  assert.equal(window.location.pathname, "/rounds/" + id)
})
