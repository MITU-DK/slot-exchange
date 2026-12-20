import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { JSDOM } from "jsdom"

test("the privacy page is public and says what is kept, without any sign-in", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/privacy" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const calls = []
  t.mock.method(globalThis, "fetch", async path => { calls.push(path); return Response.json({}, { status: 500 }) })
  const { screen } = await import("@testing-library/dom")
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  await screen.findByRole("heading", { name: "Privacy" })
  assert.match(document.body.textContent, /Google account ID/)
  assert.match(document.body.textContent, /never shows your choices to other students/i)
  assert.match(document.body.textContent, /sign-in cookie/i)
  assert.ok(screen.getByRole("link", { name: /return home|Home/i }))
  assert.deepEqual(calls, [])
  assert.equal(document.title, "Privacy · Slot Exchange")
})
