import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

test("participant demo uses only preview and keeps the original time until unanimity", async t => {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), {
    url: "http://127.0.0.1:8000/demo/participant",
  })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const request = globalThis.fetch
  const fetchMock = t.mock.method(globalThis, "fetch", (path, init) => {
    assert.equal(path, "/preview")
    assert.equal(init.method, "POST")
    return request(new URL(path, document.baseURI), init)
  })
  const { screen } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const user = userEvent.setup({ document })
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}`)
  const click = async name => user.click(await screen.findByRole("button", { name }, { timeout: 10000 }))
  await click("Select all")
  assert.equal(screen.getAllByRole("checkbox", { checked: true }).length, 5)
  await click("Clear selection")
  assert.equal(screen.queryByRole("checkbox", { checked: true }), null)
  assert.equal(fetchMock.mock.callCount(), 0)
  for (const [slot, response] of [["10:30", "Deadline passes"], ["10:00", "Everyone accepts"]]) {
    await user.click(await screen.findByLabelText(slot))
    await click("Find my swap")
    await screen.findByText("Proposed slot · " + slot, {}, { timeout: 10000 })
    await click("Accept exchange")
    assert.ok(screen.getByText("Your current slot · 09:00"))
    await click(response)
    assert.ok(screen.getByText("Your current slot · " + (slot === "10:30" ? "09:00" : "10:00")))
    await click("Start over")
  }
  await user.click(screen.getByLabelText("09:30"))
  await click("Find my swap")
  await screen.findByText(/no offer for you/, {}, { timeout: 10000 })
  await click("Start over")
  await click("Keep my slot")
  assert.ok(screen.getByText(/You opted out/))
  assert.equal(fetchMock.mock.callCount(), 3)
})
