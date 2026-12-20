import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import { JSDOM } from "jsdom"

async function render(t, canCreate) {
  const dom = new JSDOM(readFileSync("dist/index.html", "utf8"), { url: "https://localhost/rounds/new" })
  const { window } = dom
  Object.assign(globalThis, { window, document: window.document, MutationObserver: window.MutationObserver })
  t.after(() => window.close())
  const writes = []
  t.mock.method(globalThis, "fetch", async (path, options) => {
    if (path === "/api/auth/session") return Response.json({ subject: "club", can_create: canCreate })
    assert.equal(path, "/api/rounds")
    assert.equal(options.method, "POST")
    writes.push(JSON.parse(options.body))
    return Response.json({ round_id: "00000000-0000-0000-0000-000000000042" }, { status: 201 })
  })
  const { within, fireEvent } = await import("@testing-library/dom")
  const { userEvent } = await import("@testing-library/user-event")
  const entry = document.querySelector('script[type="module"]').getAttribute("src")
  await import(`../dist${entry}?create=${canCreate}`)
  return { screen: within(document.body), user: userEvent.setup({ document }), writes, fireEvent }
}

test("only authorized organizers see the form", async t => {
  const { screen, writes } = await render(t, false)
  await screen.findByText(/cannot create rounds/)
  assert.equal(screen.queryByLabelText("Round name"), null)
  assert.deepEqual(writes, [])
})

test("import, fix a duplicate, review, edit and create once", async t => {
  const { screen, user, writes, fireEvent } = await render(t, true)
  await user.type(await screen.findByLabelText("Round name"), "Placement interviews")
  const change = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
  await user.selectOptions(screen.getByLabelText("Activity type"), "viva")
  await user.selectOptions(screen.getByLabelText("Matching priority"), "fairness")
  change("Venue (optional)", "Room 201")
  change("Participant instructions (optional)", "Bring your project.")
  change("Request cutoff", "2035-08-02T10:00")
  change("Response deadline", "2035-08-02T11:00")
  assert.ok(await screen.findByText("1h for review, publication and responses."))
  await user.click(screen.getByRole("button", { name: "Continue to participants" }))
  const file = new window.File(['owner,slot\r\n001,"Mon, 09:00"\r\n001,10:00'], "round.csv", { type: "text/csv" })
  if (!file.text) file.text = async () => 'owner,slot\r\n001,"Mon, 09:00"\r\n001,10:00'
  await user.upload(screen.getByLabelText("Import CSV or Excel"), file)
  await screen.findByDisplayValue("Mon, 09:00")
  const click = name => user.click(screen.getByRole("button", { name }))
  assert.equal(screen.getByRole("button", { name: "Add to draft" }).disabled, true)
  await screen.findByText("Row 2 repeats a roster ID.")
  change("ID · file row 3", "002")
  await click("Add to draft")
  assert.equal(screen.getByLabelText("Roster ID 2").value, "002")
  await click("+ Add participant")
  await click("Remove row 3")
  await click("Review round")
  await screen.findByText("Review Placement interviews")
  assert.ok(screen.getByText("Viva · Room 201"))
  assert.ok(screen.getByText("Bring your project."))
  await click("Edit participants")
  change("Slot 2", "Mon, 10:30")
  await click("Review round")
  assert.deepEqual(writes, [])
  assert.ok(await screen.findByText("002 · 10:00 → Mon, 10:30"))
  await click("Create round")
  await screen.findByText("Placement interviews is open")
  assert.equal(writes.length, 1)
  assert.deepEqual(writes[0].assignments, [{owner:"001",slot:"Mon, 09:00"}, {owner:"002",slot:"Mon, 10:30"}])
  assert.equal(writes[0].activity_type, "viva")
  assert.equal(writes[0].objective, "fairness")
  assert.equal(writes[0].venue, "Room 201")
  assert.equal(writes[0].instructions, "Bring your project.")
  assert.equal(writes[0].organizer, "club")
  assert.equal(writes[0].request_cutoff, new Date("2035-08-02T10:00").toISOString())
  await click("Copy link")
  const url = await window.navigator.clipboard.readText()
  assert.equal(url, "https://localhost/rounds/00000000-0000-0000-0000-000000000042")
  assert.equal(screen.getByRole("link", { name: "Manage round" }).href, url + "/manage")
})
