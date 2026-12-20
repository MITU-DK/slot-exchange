import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { setTimeout as wait } from "node:timers/promises"
import { JSDOM } from "jsdom"

async function until(check) {
  for (let i = 0; i < 200; i++) {
    if (check()) return
    await wait(20)
  }
  assert.fail(document.body.textContent)
}

// Start FastAPI on port 8000 before running this integration test.
test("organizer edits the sample, compares offers and retries a failed request", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), {
    url: "http://127.0.0.1:8000/demo",
  })
  const { window } = dom
  Object.defineProperty(window, "innerWidth", { value: 375 })
  Object.assign(globalThis, {
    window, document: window.document, MutationObserver: window.MutationObserver,
  })
  t.after(() => window.close())
  const request = globalThis.fetch
  let offline = false
  t.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, "/preview")
    assert.equal(options.method, "POST")
    if (offline) throw new TypeError("Network unavailable")
    return request(new URL(path, document.baseURI), options)
  })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  const counts = () => Array.from(document.querySelectorAll("strong"), e => e.textContent)
  const button = text => [...document.querySelectorAll("button")].find(b => b.textContent === text)

  await until(() => counts()[1] === "6 of 6 proposed")
  assert.match(document.body.textContent, /Pairing A with B blocks two separate exchanges/)
  assert.equal(counts()[0], "2 of 6 proposed")
  assert.equal(document.querySelectorAll(".diagram svg").length, 3)
  assert.match(document.querySelector("thead").textContent, /09:00S1.*11:30S6/)
  const choice = document.querySelector('[aria-label="D accepts S1"]')
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  await user.tab()
  assert.equal(document.activeElement.textContent, "Skip to content")
  assert.equal(document.activeElement.hash, "#main-content")
  await user.tab()
  assert.equal(document.activeElement.textContent, "Slot Exchange")
  await user.tab()
  assert.equal(document.activeElement.textContent, "How it works")
  await user.tab()
  assert.equal(document.activeElement.textContent, "Demo")
  await user.tab()
  assert.equal(document.activeElement.textContent, "Sign in")
  await user.tab()
  assert.equal(document.activeElement.pathname, "/demo/participant")
  await user.tab()
  assert.equal(document.activeElement, button("Reset sample"))
  await user.tab()
  assert.equal(document.activeElement.getAttribute("aria-label"), "A accepts S2")
  assert.equal(choice.getAttribute("aria-description"), "09:00")
  choice.focus()
  await until(() => document.querySelectorAll(".diagram circle[stroke]").length === 1)
  assert.equal(document.querySelector(".diagram circle[stroke]").parentNode.textContent, "D")
  assert.equal(document.activeElement, choice)
  await user.keyboard("[Space]")
  await until(() => counts()[1] === "3 of 6 proposed")
  assert.match(document.body.textContent, /1 more person/)
  assert.equal(document.activeElement, choice)
  button("Show list").click()
  await until(() => document.querySelector(".moves"))
  assert.match(document.body.textContent, /B takes S5 from E/)

  button("Clear choices").click()
  await until(() => document.querySelectorAll(".empty").length === 2)
  assert.ok(button("Show diagram"), "list selection survives preference edits")
  offline = true
  button("Reset sample").click()
  await until(() => button("Retry"))
  assert.deepEqual(counts(), [])
  offline = false
  button("Retry").focus()
  await user.keyboard("[Enter]")
  await until(() => counts()[1] === "6 of 6 proposed")
})
