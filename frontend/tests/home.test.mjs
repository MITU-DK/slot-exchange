import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

test("home explains a unanimous rotation without accessing any account or round", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const request = t.mock.method(globalThis, "fetch", () => { throw new Error("Unexpected request") })
  const { screen } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  const decline = await screen.findByRole("button", { name: "One declines" })
  const schedule = () => Array.from(screen.getAllByRole("list")[1].children, item => item.textContent)
  assert.deepEqual(schedule(), ["09:00Priya", "09:30Rahul", "10:00Aman"])
  await user.click(decline)
  assert.equal(decline.getAttribute("aria-pressed"), "true")
  assert.deepEqual(schedule(), ["09:00Rahul", "09:30Aman", "10:00Priya"])
  await user.click(screen.getByRole("button", { name: "All agree" }))
  assert.equal(schedule()[0], "09:00Priya")
  assert.equal(screen.getByRole("link", { name: "Try as a student" }).pathname, "/demo/participant")
  assert.equal(screen.getByRole("link", { name: "Try as an organizer" }).pathname, "/demo")
  assert.equal(screen.getByRole("link", { name: "Sign in" }).pathname, "/account")
  assert.equal(request.mock.callCount(), 0)
})
