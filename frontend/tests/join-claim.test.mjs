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

test("a student opens a join link, claims the seat only after pressing the button", async t => {
  const id = "00000000-0000-0000-0000-0000000000cc"
  let claimed = false
  const { screen, user, calls } = await open(t, "https://localhost/join#secret-code", path => {
    if (path === "/api/auth/session") return Response.json({ subject: "student", can_create: false })
    if (path === "/api/rounds/join") { claimed = true; return Response.json({ round_id: id }) }
    return Response.json([])
  })
  const button = await screen.findByRole("button", { name: "Claim my slot" })
  assert.equal(claimed, false)
  await user.click(button)
  await screen.findByRole("status")
  const post = calls.find(call => call.path === "/api/rounds/join")
  assert.deepEqual(post.body, { code: "secret-code" })
  assert.equal(post.method, "POST")
})
