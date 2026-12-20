import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { JSDOM } from "jsdom"

async function openAccount(t, onSample) {
  // The page tries to navigate after a sample is made. jsdom cannot, so keep its console quiet.
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), {
    url: "https://localhost/account",
  })
  const { window } = dom
  window.WebSocket = class { close() {} }
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const interval = globalThis.setInterval
  t.mock.method(globalThis, "setInterval", (...args) => interval(...args).unref())
  // TanStack Query keeps its five-minute cache timers alive. They must not hold the test process open.
  const timeout = globalThis.setTimeout
  t.mock.method(globalThis, "setTimeout", (fn, ms, ...args) => {
    const timer = timeout(fn, ms, ...args)
    return ms >= 60000 ? timer.unref() : timer
  })
  const calls = []
  t.mock.method(globalThis, "fetch", async (path, options = {}) => {
    calls.push((options.method ?? "GET") + " " + path)
    if (path === "/api/auth/session") return Response.json({ subject: "visitor", can_create: false })
    if (path === "/api/rounds/sample") return onSample()
    if (path === "/api/rounds") return Response.json([])
    return Response.json([])
  })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  const { screen } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  return { screen, user: userEvent.setup({ document }), calls }
}

test("a visitor is told when the sample limit is reached, retries and gets a link to the new round", async t => {
  let refuse = true
  const id = "00000000-0000-0000-0000-0000000000bb"
  const { screen, user, calls } = await openAccount(t, () => refuse
    ? Response.json({ detail: "You already have 3 sample rounds. Open one from My rounds." }, { status: 409 })
    : Response.json({ round_id: id }, { status: 201 }))
  const button = await screen.findByRole("button", { name: "Try a live sample round" })
  await user.click(button)
  assert.match((await screen.findByRole("alert")).textContent, /3 sample rounds/)
  assert.equal(screen.queryByRole("link", { name: /Open your sample round/ }), null)
  assert.equal(button.disabled, false)
  refuse = false
  await user.click(button)
  const link = await screen.findByRole("link", { name: /Open your sample round/ })
  assert.equal(link.getAttribute("href"), "/rounds/" + id)
  assert.equal(calls.filter(call => call === "POST /api/rounds/sample").length, 2)
})
