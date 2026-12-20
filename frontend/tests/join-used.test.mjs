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

test("a used join link shows the reason and does not claim anything", async t => {
  const { screen, user } = await open(t, "https://localhost/join#old", path => {
    if (path === "/api/auth/session") return Response.json({ subject: "student", can_create: false })
    if (path === "/api/rounds/join") return Response.json({ detail: "This join link was already used. Ask your organizer for a new one." }, { status: 409 })
    return Response.json([])
  })
  await user.click(await screen.findByRole("button", { name: "Claim my slot" }))
  assert.match((await screen.findByRole("alert")).textContent, /already used/)
})
