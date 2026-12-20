import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

test("unconfigured sign-in offers the demo without opening a private round", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/account" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  t.mock.method(globalThis, "fetch", async path => {
    assert.equal(path, "/api/auth/session")
    return Response.json({ detail: "Google sign-in is not configured" }, { status: 503 })
  })
  const { screen } = await import("@testing-library/dom")
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  await screen.findByRole("heading", { name: "Sign-in is unavailable" })
  assert.equal(screen.getByRole("link", { name: "Try the demo" }).pathname, "/demo")
  assert.equal(screen.queryByRole("button", { name: "Retry" }), null)
})
