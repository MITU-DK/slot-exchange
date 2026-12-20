import { readFileSync } from "node:fs"
import { test, expect } from "playwright/test"

test("narrow preview recomputes through the API and recovers after failure", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto("/")
  await page.getByRole("button", { name: "One declines" }).click()
  await expect(page.getByRole("status")).toContainText("keep their original times")
  await page.getByRole("link", { name: "Try as an organizer" }).click()
  await expect(page).toHaveURL(/\/demo$/)
  await expect(page.getByText("2 of 6 proposed")).toBeVisible()
  await expect(page.getByText("6 of 6 proposed")).toBeVisible()
  const choice = page.getByRole("checkbox", { name: "D accepts S1" })
  await choice.press("Space")
  await expect(page.getByText("3 of 6 proposed")).toBeVisible()
  await expect(choice).toBeFocused()
  await page.getByText("Show list").click()
  await expect(page.getByText("B takes S5 from E")).toBeVisible()
  await page.getByText("Clear choices").click()
  await expect(page.getByText("No exchanges possible")).toHaveCount(2)
  await page.route("**/preview", route => route.abort(), { times: 1 })
  await page.getByText("Reset sample").click()
  await page.getByText("Retry").click()
  await expect(page.getByText("6 of 6 proposed")).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test("two participants confirm a pair and the organizer sees the result", async ({ browser, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires isolated Compose test sessions")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  async function viewer(owner) {
    const context = await browser.newContext({ baseURL, ignoreHTTPSErrors: true })
    await context.addCookies([{
      name: "__Host-slot-session", value: sessions[owner], url: baseURL + "/",
      secure: true, httpOnly: true, sameSite: "Strict",
    }])
    return context.newPage()
  }
  const club = await viewer("club")
  const a = await viewer("A")
  const b = await viewer("B")
  let participantSocket
  let disconnected = false
  await a.routeWebSocket("**/events/me", socket => {
    if (disconnected) return socket.close()
    participantSocket = socket
    socket.connectToServer()
  })
  const response = await club.request.post("/api/rounds", { data: {
    organizer: "club", time_zone: "UTC",
    request_cutoff: new Date(Date.now() + 15000).toISOString(),
    proposal_expiry: new Date(Date.now() + 120000).toISOString(),
    assignments: [{ owner: "A", slot: "S1" }, { owner: "B", slot: "S2" }],
  } })
  expect(response.status()).toBe(201)
  const path = "/rounds/" + (await response.json()).round_id
  for (const [page, target] of [[a, "S2"], [b, "S1"]]) {
    await page.goto(path)
    await page.getByRole("checkbox", { name: target }).check()
    await page.getByText("Save choices").click()
    await expect(page.getByText("Choices saved.")).toBeVisible()
  }
  const inbox = await a.context().newPage()
  await inbox.setViewportSize({ width: 360, height: 740 })
  await inbox.goto("/account/requests")
  await expect(inbox.getByText("1 choice saved")).toBeVisible()
  await inbox.getByRole("link", { name: "Edit choices" }).click()
  await inbox.getByRole("link", { name: "Back to requests" }).click()
  await inbox.getByRole("link", { name: /^Offers/ }).click()
  await expect(inbox.getByText(/No pending offers/)).toBeVisible()
  await club.goto(path + "/manage")
  await expect(a.getByText("Preference changes are closed.")).toBeVisible({ timeout: 25000 })
  await club.getByText("Freeze and preview", { exact: true }).click()
  await club.getByText("Publish plan", { exact: true }).click()
  await club.getByText("Confirm publication", { exact: true }).click()
  await expect(a.getByText("Proposed slot · S2")).toBeVisible()
  await expect(b.getByText("Proposed slot · S1")).toBeVisible()
  await expect(inbox.getByText("Your response needed")).toBeVisible()
  expect(await inbox.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await inbox.getByRole("link", { name: "Overview" }).click()
  const review = inbox.getByRole("link", { name: "Review offer" })
  await expect(review).toBeInViewport()
  await expect(review).toHaveAttribute("href", path)
  await expect(inbox.locator(".decision-slots")).toContainText("S1")
  await expect(inbox.locator(".decision-slots")).toContainText("S2")
  await a.getByText("Accept exchange").click()
  await a.getByRole("button", { name: "Confirm acceptance" }).click()
  await expect(a.getByText(/Waiting for 1 more response/)).toBeVisible()
  await inbox.getByRole("button", { name: "Refresh", exact: true }).click()
  await expect(review).toHaveCount(0)
  await inbox.getByRole("link", { name: /^Offers/ }).click()
  await expect(inbox.getByText(/Accepted · Waiting/)).toBeVisible()
  await expect(club.getByText("1 of 2 responded")).toBeVisible()
  await expect(club.getByText("Download final CSV")).toHaveCount(0)
  disconnected = true
  await participantSocket.close()
  await expect(a.getByText(/Reconnecting/)).toBeVisible()
  await b.getByText("Accept exchange").click()
  await b.getByRole("button", { name: "Confirm acceptance" }).click()
  await expect(b.getByText("Your current slot · S1")).toBeVisible()
  await expect(a.getByText("Your current slot · S1")).toBeVisible()
  disconnected = false
  await expect(a.getByText("Your current slot · S2")).toBeVisible({ timeout: 20000 })
  await expect(inbox.getByText(/No pending offers/)).toBeVisible()
  await inbox.getByRole("link", { name: /^History/ }).click()
  await expect(inbox.getByText("Exchange confirmed")).toBeVisible()
  await expect(inbox.getByRole("link", { name: "View outcome" })).toHaveAttribute("href", path + "?from=history")
  await inbox.close()
  await expect(club.getByText("Exchange 1 · confirmed")).toBeVisible()
  const downloading = club.waitForEvent("download")
  await club.getByRole("button", { name: "Download final CSV" }).click()
  const download = await downloading
  const stream = await download.createReadStream()
  let csv = ""
  for await (const chunk of stream) csv += chunk.toString()
  expect(csv.trim().split(/\r?\n/)).toEqual(["owner,slot", "B,S1", "A,S2"])
  await a.goto("/account")
  await expect(a.getByText("Unread updates (1)")).toBeVisible()
  await a.getByRole("button", { name: "Mark as read" }).click()
  await expect(a.getByText("Unread updates (1)")).toHaveCount(0)
  await a.reload()
  await a.getByText("Round activity").click()
  await expect(a.locator(".timeline li").filter({ hasText: "Swap confirmed" })).toBeVisible()
  await expect(a.getByText("Unread updates (1)")).toHaveCount(0)
  await a.getByRole("button", { name: /History/ }).click()
  await expect(a.getByText("Exchange confirmed")).toBeVisible()
  for (const page of [a, b, club]) await page.context().close()
})

test("organizer creates a named round from a CSV and reviews assignments", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires isolated Compose test sessions")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.goto("/account")
  await page.getByRole("link", { name: "New round" }).click()
  await page.getByLabel("Round name").fill("Project assessment")
  await page.getByLabel("Activity type").selectOption("viva")
  await page.getByLabel("Matching priority").selectOption("fairness")
  await page.getByLabel("Venue (optional)").fill("Room 201")
  await page.getByLabel("Participant instructions (optional)").fill("Bring your project.")
  await page.getByLabel("Request cutoff").fill("2035-06-01T09:00")
  await page.getByLabel("Response deadline").fill("2035-06-01T12:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  await page.getByLabel("Import CSV").setInputFiles({
    name: "round.csv", mimeType: "text/csv", buffer: Buffer.from("owner,slot\nA,10:00\nB,11:00"),
  })
  await page.getByRole("button", { name: "Add to draft" }).click()
  await expect(page.getByLabel("Slot 2", { exact: true })).toHaveValue("11:00")
  await page.getByText("Review round", { exact: true }).click()
  await page.getByText("Create round", { exact: true }).click()
  await page.getByRole("link", { name: "Manage round" }).click()
  await expect(page.getByRole("heading", { name: "Project assessment" })).toBeVisible()
  await expect(page.getByText("Viva · Room 201")).toBeVisible()
  await expect(page.getByText("Matching priority · Best worst rank")).toBeVisible()
  await expect(page.getByText("Bring your project.")).toBeVisible()
  await page.getByText(/View roster/).click()
  await expect(page.getByText("11:00", { exact: true })).toBeVisible()
})

test("anonymous visitors can try a three-way exchange when login is disabled", async ({ page }) => {
  const ready = await page.request.get("/api/ready")
  expect(ready.status()).toBe(200)
  const { authentication } = await ready.json()
  test.skip(authentication !== "demo", "Requires a demo deployment")
  await page.goto("/account")
  await expect(page.getByRole("heading", { name: "Sign-in is unavailable" })).toBeVisible()
  await page.getByRole("link", { name: "Try the demo" }).click()
  await page.getByRole("link", { name: /Try as a participant/ }).click()
  await page.getByLabel("10:00").check()
  await page.getByRole("button", { name: "Find my swap" }).click()
  await expect(page.getByText(/Three-way exchange ·/)).toBeVisible()
  await page.getByRole("button", { name: "Accept exchange" }).click()
  await expect(page.getByText("Your current slot · 09:00")).toBeVisible()
  await page.getByRole("button", { name: "Everyone accepts" }).click()
  await expect(page.getByText("Your current slot · 10:00")).toBeVisible()
})

test("signing out clears the account in a second tab", async ({ context, page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires isolated Compose test sessions")
  await context.addCookies([{
    name: "__Host-slot-session", value: JSON.parse(process.env.SLOT_TEST_SESSIONS).club,
    url: baseURL + "/", secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const other = await context.newPage()
  for (const tab of [page, other]) {
    await tab.goto("/account")
    await expect(tab.getByRole("link", { name: "New round" })).toBeVisible()
  }
  await page.getByRole("button", { name: "Sign out" }).click()
  await expect(other.getByRole("heading", { name: "Sign-in is unavailable" })).toBeVisible()
  await expect(other.getByRole("link", { name: "New round" })).toHaveCount(0)
})

for (const outcome of ["all_accept", "D_declines_all_others_accept"]) {
  test(`six-person campus round · ${outcome}`, async ({ page, baseURL }) => {
    test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires isolated Compose test sessions")
    const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
    const fixture = name => JSON.parse(readFileSync(new URL("../../examples/" + name + ".json", import.meta.url)))
    const { participants } = fixture("round")
    const expected = fixture("expected")
    const asStudent = owner => ({ Cookie: "__Host-slot-session=" + sessions[owner] })
    await page.context().addCookies([{
      name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
      secure: true, httpOnly: true, sameSite: "Strict",
    }])
    const created = await page.request.post("/api/rounds", { data: {
      title: "Six-person demo", activity_type: "presentation", venue: "Seminar hall",
      organizer: "club", time_zone: "UTC",
      request_cutoff: new Date(Date.now() + 8000).toISOString(),
      proposal_expiry: new Date(Date.now() + 120000).toISOString(),
      assignments: participants.map(({ owner, slot }) => ({ owner, slot })),
    } })
    expect(created.status()).toBe(201)
    const path = "/rounds/" + (await created.json()).round_id
    const api = "/api" + path
    for (const { owner, accepts } of participants) {
      const saved = await page.request.put(api + "/me/preferences", { headers: asStudent(owner), data: { accepts } })
      expect(saved.status()).toBe(204)
    }
    await page.goto(path + "/manage")
    await expect(page.getByText("Project presentation · Seminar hall")).toBeVisible()
    await page.getByRole("button", { name: "Freeze and preview" }).click({ timeout: 20000 })
    await expect(page.getByText("2 of 6", { exact: true })).toBeVisible()
    await expect(page.getByText("6 of 6", { exact: true })).toBeVisible()
    if (outcome === "all_accept") {
      await page.setViewportSize({ width: 375, height: 812 })
      const panel = page.locator("details.simulation")
      const before = await (await page.request.get(api + "/status")).json()
      await panel.locator("summary").press("Enter")
      await expect(panel.getByText(/Direct swaps alone could help 2 of 6/)).toBeVisible()
      await panel.getByRole("combobox").selectOption({ label: "Best worst rank" })
      await expect(panel.getByText(/Improve the lowest-ranked/)).toBeVisible()
      await expect(panel.locator("svg")).toHaveCount(1)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      expect(await (await page.request.get(api + "/status")).json()).toEqual(before)
      await panel.locator("summary").press("Enter")
    }
    await page.getByRole("button", { name: "Publish plan" }).click()
    await page.getByRole("button", { name: "Confirm publication" }).click()
    await expect(page.getByText("Waiting for 6 more responses.")).toBeVisible()
    const status = async () => (await page.request.get(api + "/status")).json()
    const roster = result => Object.fromEntries(result.assignments.map(row => [row.owner, row.slot]))
    const before = await status()
    expect(roster(before)).toEqual(expected.before_votes)
    expect(before.participating).toBe(6)
    expect(before.cycles).toEqual(["pending", "pending"])
    for (const { owner } of participants) {
      const headers = asStudent(owner)
      const personal = await (await page.request.get(api + "/me", { headers })).json()
      expect(personal.offer.offered_slot).toBe(expected.all_accept[owner])
      const decision = outcome !== "all_accept" && owner === "D" ? "decline" : "accept"
      const vote = await page.request.post("/api/proposals/" + personal.offer.proposal_id + "/votes",
        { headers, data: { decision } })
      expect(vote.status()).toBe(204)
    }
    const result = await status()
    expect(result.finalized).toBe(true)
    expect(roster(result)).toEqual(expected[outcome])
    const unanimous = outcome === "all_accept"
    expect(result.cycles).toEqual([unanimous ? "confirmed" : "declined", "confirmed"])
    await expect(page.getByText(`${unanimous ? 6 : 3} of 6 participants changed slots.`)).toBeVisible()
  })
}

test("signed-in navigation works by keyboard and returns to open invitations", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.F, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const created = await page.request.post("/api/rounds", {
    headers: { Cookie: "__Host-slot-session=" + sessions.club },
    data: {
      title: "Campus viva", activity_type: "viva", venue: "Room 6", organizer: "club", time_zone: "UTC",
      request_cutoff: new Date(Date.now() + 300000).toISOString(),
      proposal_expiry: new Date(Date.now() + 600000).toISOString(),
      assignments: [{ owner: "E", slot: "09:00" }, { owner: "F", slot: "10:00" }],
    },
  })
  expect(created.status()).toBe(201)
  await page.goto("/account")
  const nav = page.getByRole("navigation", { name: "Main" })
  await expect(nav.getByText("My rounds")).toHaveAttribute("aria-current", "page")
  await nav.getByText("My rounds").focus()
  await page.keyboard.press("Tab")
  await expect(nav.getByText("Invitations")).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(page.getByText("Campus viva")).toBeVisible()
  await expect(page.getByText("Six-person demo")).toHaveCount(0)
  await page.setViewportSize({ width: 360, height: 740 })
  await expect(nav.getByText("Invitations")).toHaveAttribute("aria-current", "page")
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.getByRole("link", { name: "View choices" }).click()
  await expect(page.getByText("Your current slot · 10:00")).toBeVisible()
  await page.getByRole("link", { name: /Back to invitations/ }).click()
  await expect(page.getByText("Campus viva")).toBeVisible()
  await nav.getByText("Account").click()
  await expect(page.getByText("Your roster ID")).toBeVisible()
  await expect(nav.getByText("Account")).toHaveAttribute("aria-current", "page")
  await nav.getByText("My rounds").click()
  await expect(page.getByRole("heading", { name: "My rounds" })).toBeVisible()
})

test("organization roles stay local to the selected campus", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const as = owner => ({ Cookie: "__Host-slot-session=" + sessions[owner] })
  const signIn = owner => page.context().addCookies([{
    name: "__Host-slot-session", value: sessions[owner], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await signIn("club")
  await page.goto("/account/profile")
  await page.getByLabel("Organization name").fill("North campus")
  await page.getByRole("button", { name: "Create organization" }).click()
  const northRow = page.getByRole("listitem").filter({ hasText: "North campus" })
  await northRow.getByText("Add a member").click()
  await northRow.getByLabel("Roster ID").fill("A")
  await northRow.getByLabel("Role").selectOption("organizer")
  await northRow.getByRole("button", { name: "Add member" }).click()
  await expect(northRow.getByText("Member added to North campus.")).toBeVisible()
  const [north] = await (await page.request.get("/api/organizations")).json()
  const south = await (await page.request.post("/api/organizations", { data: { name: "South campus" } })).json()
  const add = (org, subject, role = "member", actor = "club") => page.request.post(
    "/api/organizations/" + org.id + "/members", { headers: as(actor), data: { subject, role } })
  expect((await add(north, "B")).status()).toBe(204)
  expect((await add(north, "C")).status()).toBe(204)
  expect((await add(south, "A")).status()).toBe(204)
  expect((await add(south, "D", "organizer")).status()).toBe(204)
  expect((await add(south, "E", "member", "A")).status()).toBe(403)
  expect((await add(north, "B", "organizer")).status()).toBe(409)
  await signIn("A")
  await page.reload()
  await expect(page.getByRole("listitem").filter({ hasText: "South campus" }).getByText("New round")).toHaveCount(0)
  await northRow.getByRole("link", { name: "New round" }).click()
  await expect(page.getByText(/Only members can be assigned slots/)).toBeVisible()
  const create = (org, other) => page.request.post("/api/rounds", { data: {
    organization_id: org.id, title: "North interviews", organizer: "A", time_zone: "UTC",
    request_cutoff: new Date(Date.now() + 300000).toISOString(),
    proposal_expiry: new Date(Date.now() + 600000).toISOString(),
    assignments: [{ owner: "B", slot: "S1" }, { owner: other, slot: "S2" }],
  } })
  expect((await create(south, "D")).status()).toBe(403)
  expect((await create(north, "E")).status()).toBe(422)
  const created = await create(north, "C")
  expect(created.status()).toBe(201)
  const rid = (await created.json()).round_id
  const path = "/api/rounds/" + rid
  expect((await page.request.get(path + "/status")).status()).toBe(200)
  const rounds = async owner => (await page.request.get("/api/rounds", { headers: as(owner) })).json()
  const own = (await rounds("B")).find(r => r.id === rid)
  expect(own.organization_name).toBe("North campus")
  expect(own.activity[0].unread).toBe(true)
  expect((await rounds("D")).some(r => r.id === rid)).toBe(false)
  await signIn("D")
  for (const suffix of ["/status", "/schedule.csv", "/me"]) {
    expect((await page.request.get(path + suffix)).status()).toBe(403)
  }
  expect((await page.request.post(path + "/cancel")).status()).toBe(403)
  await page.request.put("/api/rounds/activity/" + own.activity[0].id + "/read")
  expect((await rounds("B")).find(r => r.id === rid).activity[0].unread).toBe(true)
  for (const view of ["me", "status"]) {
    const outcome = await page.evaluate(url => new Promise(resolve => {
      const ws = new WebSocket(url)
      ws.onopen = () => { ws.close(); resolve("opened") }
      ws.onclose = () => resolve("closed")
    }), baseURL.replace("https:", "wss:") + path + "/events/" + view)
    expect(outcome).toBe("closed")
  }
})

test("invited Workspace account joins without sharing a roster ID", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const signIn = owner => page.context().addCookies([{
    name: "__Host-slot-session", value: sessions[owner], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await signIn("club")
  await page.goto("/account/profile")
  await page.getByLabel("Organization name").fill("Algorithms lab")
  await page.getByRole("button", { name: "Create organization" }).click()
  const lab = page.locator(".organizations > ul > li").filter({ hasText: "Algorithms lab" })
  await lab.getByText("Invite by institutional email").click()
  await lab.getByLabel("Google Workspace email").fill("student@campus.example")
  await lab.getByRole("button", { name: "Create invitation" }).click()
  await expect(lab.getByText("student@campus.example")).toBeVisible()
  await signIn("student")
  await page.setViewportSize({ width: 360, height: 780 })
  await page.goto("/invitations")
  await page.getByRole("button", { name: "Join Algorithms lab" }).click()
  await expect(page.getByText(/Joined Algorithms lab/)).toBeVisible()
  await page.getByRole("link", { name: "See my organizations" }).click()
  await expect(page.getByRole("heading", { name: "Algorithms lab" })).toBeVisible()
  await expect(page.getByRole("link", { name: "New round" })).toHaveCount(0)
  await page.goto("/invitations")
  await expect(page.getByText("No pending organization invitations.")).toBeVisible()
})

test("an academic section belongs only to its own organization", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const create = async name => (await page.request.post("/api/organizations", { data: { name } })).json()
  const dept = await create("Computing society")
  const other = await create("Engineering society")
  for (const org of [dept, other]) {
    const added = await page.request.post("/api/organizations/" + org.id + "/members",
      { data: { subject: "F", role: "member" } })
    expect(added.status()).toBe(204)
  }
  await page.goto("/account/profile")
  const row = page.locator(".organizations > ul > li").filter({ hasText: dept.name })
  await row.getByText("Academic sections").click()
  for (const [label, value] of [["Department", "CSE"], ["Semester", "Spring 2027"], ["Course", "CS204"], ["Section", "A"]]) {
    await row.getByLabel(label, { exact: true }).fill(value)
  }
  await row.getByRole("button", { name: "Add section" }).click()
  const label = "CSE · Spring 2027 · CS204 · Section A"
  await expect(row.getByText(label)).toBeVisible()
  const path = "/api/organizations/" + dept.id + "/sections"
  const [scope] = await (await page.request.get(path)).json()
  const student = { Cookie: "__Host-slot-session=" + sessions.F }
  expect((await page.request.get(path, { headers: student })).status()).toBe(403)
  expect((await page.request.post(path, {
    data: { department: " cse ", semester: scope.semester, course: scope.course, section: "a" },
  })).status()).toBe(409)
  const wrong = await page.request.post("/api/rounds", { data: {
    organizer: "club", time_zone: "UTC", organization_id: other.id, section_id: scope.id,
    request_cutoff: "2035-08-02T09:00:00Z", proposal_expiry: "2035-08-02T10:00:00Z",
    assignments: [{ owner: "F", slot: "S1" }, { owner: "club", slot: "S2" }],
  } })
  expect(wrong.status()).toBe(422)
  await row.getByRole("link", { name: "New round" }).click()
  await page.getByLabel("Academic section").selectOption(scope.id)
  await page.getByLabel("Round name").fill("Algorithms viva")
  await page.getByLabel("Activity type").selectOption("viva")
  await page.getByLabel("Request cutoff").fill("2035-08-02T09:00")
  await page.getByLabel("Response deadline").fill("2035-08-02T10:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  for (const [index, owner] of ["F", "club"].entries()) {
    await page.getByLabel("Email or roster ID " + (index + 1)).fill(owner)
    await page.getByLabel("Slot " + (index + 1), { exact: true }).fill("S" + (index + 1))
  }
  await page.getByRole("button", { name: "Review round" }).click()
  await expect(page.getByText(label)).toBeVisible()
  await page.getByRole("button", { name: "Create round" }).click()
  await page.getByRole("link", { name: "Manage round" }).click()
  await expect(page.getByText(label)).toBeVisible()
  const list = await (await page.request.get("/api/rounds", { headers: student })).json()
  const round = list.find(item => item.title === "Algorithms viva")
  expect(round.academic).toEqual(scope)
  const personal = await page.request.get("/api/rounds/" + round.id + "/me", { headers: student })
  expect((await personal.json()).academic).toEqual(scope)
})

test("section staff lose live roster access when an administrator revokes it", async ({ page, browser, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const cookie = who => ({
    name: "__Host-slot-session", value: sessions[who], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  })
  await page.context().addCookies([cookie("club")])
  const staff = await browser.newContext({ baseURL, ignoreHTTPSErrors: true })
  await staff.addCookies([cookie("D")])
  const viewer = await staff.newPage()
  const create = async (path, data) => {
    const result = await page.request.post("/api/" + path, { data })
    expect(result.status()).toBe(201)
    return result.json()
  }
  const org = await create("organizations", { name: "Systems department" })
  const root = "organizations/" + org.id
  for (const subject of ["D", "E"]) {
    expect((await page.request.post("/api/" + root + "/members", { data: { subject, role: "member" } })).status()).toBe(204)
  }
  const rounds = []
  for (const section of ["A", "B"]) {
    const scope = await create(root + "/sections", { department: "CS", semester: "IV", course: "OS", section })
    const round = await create("rounds", {
      title: "OS lab " + section, organizer: "club", time_zone: "UTC",
      organization_id: org.id, section_id: scope.id,
      request_cutoff: "2035-08-02T09:00:00Z", proposal_expiry: "2035-08-02T10:00:00Z",
      assignments: [{ owner: "E", slot: "Lab 1" }, { owner: "club", slot: "Lab 2" }],
    })
    rounds.push({ scope, path: "/rounds/" + round.round_id })
  }
  const [{ scope, path }, other] = rounds
  const grants = "/api/" + root + "/sections/" + scope.id + "/delegates"
  expect((await staff.request.get(grants)).status()).toBe(403)
  expect((await staff.request.get("/api" + path + "/status")).status()).toBe(403)
  await page.setViewportSize({ width: 375, height: 760 })
  await page.goto("/account/profile")
  const row = page.locator(".organizations > ul > li").filter({ hasText: org.name })
  await row.getByText("Academic sections").click()
  const panel = row.locator("li").filter({ hasText: /CS · IV · OS · Section A/ })
  await panel.getByText("Section access", { exact: true }).click()
  const grant = async role => {
    await panel.getByLabel("Member email or roster ID").fill("D")
    await panel.getByLabel("Section role").selectOption(role)
    await panel.getByRole("button", { name: "Grant access" }).click()
    await expect(panel.getByRole("button", { name: "Revoke access for D" })).toBeVisible()
  }
  await grant("faculty")
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await staff.request.get("/api" + other.path + "/status")).status()).toBe(403)
  expect((await staff.request.post("/api" + path + "/cancel")).status()).toBe(403)
  expect((await staff.request.get("/api" + path + "/schedule.csv")).status()).toBe(403)
  await viewer.goto("/account")
  await viewer.locator('a[href="' + path + '/manage"]').click()
  await expect(viewer.getByText("Faculty view")).toBeVisible()
  await viewer.getByText("View roster (2)").click()
  await expect(viewer.getByText("Lab 1", { exact: true })).toBeVisible()
  await panel.getByRole("button", { name: "Revoke access for D" }).click()
  await expect(viewer.getByText(/do not have access/)).toBeVisible({ timeout: 10000 })
  await expect(viewer.getByText("Lab 1", { exact: true })).toHaveCount(0)
  expect((await staff.request.get("/api" + path + "/status")).status()).toBe(403)
  await grant("coordinator")
  expect((await staff.request.get("/api" + path + "/schedule.csv")).status()).toBe(409)
  expect((await staff.request.post("/api" + path + "/cancel")).status()).toBe(403)
  await staff.close()
})

test("organization settings affect future invites and history stays private", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const create = async name => (await page.request.post("/api/organizations", { data: { name } })).json()
  const org = await create("Networks")
  const other = await create("Unrelated lab")
  const root = "/api/organizations/" + org.id
  const invite = async email => (await page.request.post(root + "/invitations", { data: { email } })).json()
  const first = await invite("before@example.edu")
  expect((await page.request.post(root + "/members", { data: { subject: "B", role: "organizer" } })).status()).toBe(204)
  const headers = { Cookie: "__Host-slot-session=" + sessions.B }
  const data = { name: "Networks Lab", invitation_days: 3 }
  expect((await page.request.get(root + "/history", { headers })).status()).toBe(403)
  expect((await page.request.put(root + "/settings", { data, headers })).status()).toBe(403)
  expect((await page.request.put(root + "/settings", { data: { ...data, invitation_days: 31 } })).status()).toBe(422)
  expect((await page.request.put(root + "/settings", { data: { ...data, name: other.name } })).status()).toBe(409)
  await page.setViewportSize({ width: 375, height: 760 })
  await page.goto("/account/profile")
  const row = page.locator(".organizations > ul > li").filter({ hasText: "Networks" })
  await row.getByText("Background tasks").click()
  await expect(row.getByText("No failed or overdue tasks.")).toBeVisible()
  await row.getByText("Organization settings").click()
  await row.getByLabel("Display name").fill(data.name)
  await row.getByLabel("Days to accept new invitations").fill("3")
  await row.getByRole("button", { name: "Save settings" }).click()
  await expect(row.getByText("Settings saved.")).toBeVisible()
  await expect(row.getByRole("heading", { name: data.name })).toBeVisible()
  const second = await invite("after@example.edu")
  const pending = await (await page.request.get(root + "/invitations")).json()
  expect(pending.find(item => item.id === first.id).expires_at).toBe(first.expires_at)
  expect((Date.parse(first.expires_at) - Date.parse(second.expires_at)) / 86400000).toBeCloseTo(4, 2)
  await row.getByText("Access history").click()
  await expect(row.getByText("Changed invitation lifetime")).toBeVisible()
  await expect(row.getByText("Added organizer")).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const history = await (await page.request.get(root + "/history")).json()
  expect(history).toHaveLength(6)
  expect(JSON.stringify(history)).not.toContain("@example.edu")
  expect(JSON.stringify(history)).not.toContain(other.name)
  const older = await (await page.request.get(root + "/history?before=" + history[2].id)).json()
  expect(older).toEqual(history.slice(3))
})

test.describe("weekly timetable", () => {
  test.use({ timezoneId: "Asia/Kolkata", viewport: { width: 375, height: 780 } })

  test("scheduled slots survive review, show overlaps and switch zones", async ({ page, baseURL }) => {
    test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
    const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
    const signIn = who => page.context().addCookies([{
      name: "__Host-slot-session", value: sessions[who], url: baseURL + "/",
      secure: true, httpOnly: true, sameSite: "Strict",
    }])
    await signIn("club")
    await page.goto("/rounds/new")
    await page.getByLabel("Round name").fill("Operating systems")
    await page.getByLabel("Request cutoff").fill("2035-06-01T09:00")
    await page.getByLabel("Response deadline").fill("2035-06-01T12:00")
    await page.getByRole("button", { name: "Continue to participants" }).click()
    await page.getByLabel("Add slot times").check()
    for (const [i, owner] of ["A", "B"].entries()) {
      await page.getByLabel("Roster ID " + (i + 1), { exact: true }).fill(owner)
      await page.getByLabel("Slot " + (i + 1), { exact: true }).fill("Room " + (i + 1))
      await page.getByLabel("Starts · row " + (i + 1)).fill("2035-06-05T1" + i + ":00")
      await page.getByLabel("Ends · row " + (i + 1)).fill("2035-06-05T1" + (i + 1) + ":00")
    }
    await page.getByText("Review round", { exact: true }).click()
    await expect(page.locator(".roster-list .slot-time")).toHaveCount(2)
    await page.getByText("Create round", { exact: true }).click()
    await expect(page.getByRole("link", { name: "Manage round" })).toBeVisible()
    for (const [title, start, end] of [["Adjacent", "05:30", "06:30"], ["Parallel", "06:00", "06:45"]]) {
      const response = await page.request.post("/api/rounds", { data: {
        organizer: "club", title, time_zone: "UTC", request_cutoff: "2035-06-01T09:00Z",
        proposal_expiry: "2035-06-01T12:00Z", assignments: ["A", "B"].map(owner => ({
          owner, slot: owner, starts_at: "2035-06-05T" + start + "Z", ends_at: "2035-06-05T" + end + "Z",
        })),
      } })
      expect(response.status()).toBe(201)
    }
    await signIn("A")
    await page.goto("/account")
    const agenda = page.getByRole("region", { name: "My timetable" })
    await expect(agenda.locator("article")).toHaveCount(3)
    await expect(agenda.locator(".overlap")).toHaveCount(2)
    await expect(agenda.locator("article").first()).not.toContainText("Overlaps")
    await expect(agenda.locator("article").first()).toContainText("10:00")
    await agenda.getByLabel("Timetable time zone").selectOption("UTC")
    await expect(agenda.locator("article").first()).toContainText("4:30")
    await agenda.getByLabel("Next week").click()
    await expect(agenda.getByText("No scheduled slots this week.")).toBeVisible()
    await agenda.getByLabel("Previous week").click()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await agenda.getByText("Operating systems").click({ timeout: 5000 })
    await expect(page.locator(".slot-grid")).toContainText("11:00")
    await expect(page.getByRole("checkbox", { name: /Room 2/ })).toBeDisabled()
    await expect(page.getByText("Overlaps another assignment")).toBeVisible()
    const path = "/api" + new URL(page.url()).pathname + "/me"
    const rejected = await page.request.put(path + "/preferences", { data: { accepts: ["Room 2"] } })
    expect(rejected.status()).toBe(409)
    expect((await (await page.request.get(path)).json()).accepts).toEqual([])
  })
})

test("a student selects a whole lab session without picking another person's seat", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const signIn = who => page.context().addCookies([{
    name: "__Host-slot-session", value: sessions[who], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await signIn("club")
  await page.goto("/rounds/new")
  await page.getByLabel("Round name").fill("Shared lab")
  await page.getByLabel("Activity type").selectOption("lab")
  await page.getByLabel("Request cutoff").fill("2035-08-01T09:00")
  await page.getByLabel("Response deadline").fill("2035-08-01T12:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  await page.getByLabel("Shared sessions").check()
  await page.getByLabel("Import CSV").setInputFiles({
    name: "seats.csv", mimeType: "text/csv",
    buffer: Buffer.from("owner,slot\nA,Morning\nB,Morning\nC,Afternoon\nD,Afternoon"),
  })
  await page.getByRole("button", { name: "Add to draft" }).click()
  await expect(page.getByLabel("Session 4", { exact: true })).toHaveValue("Afternoon")
  await page.getByRole("button", { name: "Review round" }).click()
  await expect(page.getByText("Afternoon · Seat 2")).toBeVisible()
  await page.getByRole("button", { name: "Edit participants" }).click()
  await expect(page.getByLabel("Session 4", { exact: true })).toHaveValue("Afternoon")
  await page.getByRole("button", { name: "Review round" }).click()
  await page.getByRole("button", { name: "Create round" }).click()
  const link = page.getByRole("link", { name: "Manage round" })
  await expect(link).toBeVisible()
  const path = (await link.getAttribute("href")).replace(/\/manage$/, "")
  await signIn("A")
  await page.goto(path)
  await expect(page.getByRole("checkbox")).toHaveCount(1)
  await page.getByRole("checkbox", { name: /Afternoon/ }).check()
  await page.getByRole("button", { name: "Save choices" }).click()
  await expect(page.getByText("Choices saved.")).toBeVisible()
  expect((await (await page.request.get("/api" + path + "/me")).json()).accepts)
    .toEqual(["Afternoon · Seat 1", "Afternoon · Seat 2"])
})

test("weekly lab preview and the student timetable agree on holidays and changes", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const signIn = who => page.context().addCookies([{
    name: "__Host-slot-session", value: sessions[who], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await signIn("club")
  await page.goto("/rounds/new")
  await page.getByLabel("Round name").fill("Graphics practicals")
  await page.getByLabel("Activity type").selectOption("lab")
  await page.getByLabel("Request cutoff").fill("2036-01-01T08:00")
  await page.getByLabel("Response deadline").fill("2036-01-01T09:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  await page.getByLabel("Add slot times").check()
  for (const [i, owner] of ["E", "F"].entries()) {
    await page.getByLabel("Roster ID " + (i + 1), { exact: true }).fill(owner)
    await page.getByLabel("Slot " + (i + 1), { exact: true }).fill("Bench " + owner)
    await page.getByLabel("Starts · row " + (i + 1)).fill("2036-01-08T10:00")
    await page.getByLabel("Ends · row " + (i + 1)).fill("2036-01-08T11:00")
  }
  await page.getByLabel(/Number of weeks/).fill("3")
  await page.getByRole("button", { name: "Add holiday" }).click()
  await page.getByLabel("Holiday 1").fill("2036-01-15")
  await page.getByRole("button", { name: "Change one meeting" }).click()
  await page.getByLabel("Lab session").selectOption("Bench E")
  await page.getByLabel("Original date").fill("2036-01-22")
  await page.getByLabel(/New start/).fill("2036-01-23T11:30")
  await page.getByRole("button", { name: "Review round" }).click()
  await page.getByText("Bench E · 2 meetings").click({ timeout: 5000 })
  await expect(page.getByRole("region", { name: "Lab dates" })).toContainText("11:30")
  await page.getByRole("button", { name: "Create round" }).click()
  await expect(page.getByRole("link", { name: "Manage round" })).toBeVisible()
  await signIn("E")
  await page.goto("/account")
  const week = page.getByRole("region", { name: "My timetable" })
  await expect(week.getByText("Graphics practicals")).toBeVisible()
  await week.getByLabel("Next week").click()
  await expect(week.getByText("No scheduled slots this week.")).toBeVisible()
  await week.getByLabel("Next week").click()
  await expect(week.locator("article")).toContainText("11:30")
})

test("private templates reuse event details without copying students or deadlines", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.setViewportSize({ width: 375, height: 760 })
  await page.goto("/rounds/new")
  await page.getByLabel("Round name").fill("Database viva")
  await page.getByLabel("Activity type").selectOption("viva")
  await page.getByLabel("Venue (optional)").fill("West 2")
  await page.getByLabel("Request cutoff").fill("2036-06-10T09:00")
  await page.getByLabel("Response deadline").fill("2036-06-10T10:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  for (const [i, owner] of ["A", "B"].entries()) {
    await page.getByLabel("Roster ID " + (i + 1), { exact: true }).fill(owner)
    await page.getByLabel("Slot " + (i + 1), { exact: true }).fill("Desk " + (i + 1))
  }
  await page.getByRole("button", { name: "Review round" }).click()
  await page.getByRole("button", { name: "Edit participants" }).click()
  await page.getByLabel("Slot 1", { exact: true }).fill("Desk 3")
  await page.getByRole("button", { name: "Review round" }).click()
  await expect(page.getByText("A · Desk 1 → Desk 3")).toBeVisible()
  await page.getByRole("button", { name: "Create round" }).click()
  await page.getByRole("button", { name: "Save as template" }).click()
  await expect(page.getByText("Template saved for your next round.")).toBeVisible()
  const [template] = await (await page.request.get("/api/templates")).json()
  expect(template).not.toHaveProperty("assignments")
  expect(template).not.toHaveProperty("request_cutoff")
  const headers = { Cookie: "__Host-slot-session=" + sessions.A }
  expect((await page.request.put("/api/templates/" + template.id, { headers, data: { saved: false } })).status()).toBe(403)
  await page.goto("/rounds/new")
  await page.getByText("Use a saved template").click()
  await page.getByRole("button", { name: "Use template" }).click()
  await expect(page.getByLabel("Round name")).toHaveValue("Database viva")
  await expect(page.getByLabel("Venue (optional)")).toHaveValue("West 2")
  await expect(page.getByLabel("Request cutoff")).toHaveValue("")
  await page.getByText("Use a saved template").click()
  await page.getByRole("button", { name: "Remove template" }).click()
  await expect(page.getByText("Save a template after creating a round.")).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test("Excel preview can be discarded or added as one scheduled batch", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.goto("/rounds/new")
  await page.getByLabel("Round name").fill("Excel practical")
  await page.getByLabel("Request cutoff").fill("2036-08-01T09:00")
  await page.getByLabel("Response deadline").fill("2036-08-01T11:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  await page.getByLabel("Roster ID 1").fill("B")
  await page.getByLabel("Slot 1", { exact: true }).fill("Existing")
  const file = {
    name: "times.xlsx", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: readFileSync(new URL("./fixtures/scheduled.xlsx", import.meta.url)),
  }
  await page.getByLabel("Import CSV or Excel").setInputFiles(file)
  await expect(page.getByText(/repeats a roster ID/)).toBeVisible()
  await expect(page.getByRole("button", { name: "Add to draft" })).toBeDisabled()
  await page.getByRole("button", { name: "Discard import" }).click()
  await expect(page.getByLabel("Slot 1", { exact: true })).toHaveValue("Existing")
  await expect(page.getByLabel("Slot 2", { exact: true })).toHaveValue("")
  await page.getByLabel("Remove row 1").click()
  await page.getByLabel("Import CSV or Excel").setInputFiles(file)
  await page.getByRole("button", { name: "Add to draft" }).click({ timeout: 5000 })
  await expect(page.getByLabel("Starts · row 2")).toHaveValue("2036-08-01T14:00")
  await page.getByRole("button", { name: "Review round" }).click()
  await expect(page.locator(".roster-list .slot-time")).toHaveCount(2)
  await page.getByRole("button", { name: "Create round" }).click()
  await expect(page.getByText("Excel practical is open")).toBeVisible()
})

test("Google calendar requires consent, retries a transient failure and revokes on request", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.B, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const event = { id: "a".repeat(64), title: "Lab", slot: "Bench 2", venue: "Block A",
    starts_at: "2036-01-08T10:00:00Z", ends_at: "2036-01-08T11:00:00Z" }
  let calendar = null
  let inserts = 0
  let authorized = 0
  let wrongAccount = true
  await page.route("**/api/calendar", route => route.fulfill({ json: {
    subject: "B", client_id: "test", calendar_id: calendar, events: [event],
  } }))
  await page.route("**/api/calendar/destination", route => {
    calendar = route.request().method() === "DELETE" ? null : route.request().postDataJSON().calendar_id
    return route.fulfill({ status: 204 })
  })
  await page.route("https://accounts.google.com/gsi/client", route => route.fulfill({
    contentType: "application/javascript", body: `
      window.google = { accounts: { oauth2: {
        initTokenClient(config) {
          if (config.scope !== "openid https://www.googleapis.com/auth/calendar.app.created") throw Error()
          return { requestAccessToken: () => config.callback({ access_token: "synthetic" }) }
        },
        revoke(token, callback) { callback({ successful: token === "synthetic" }) }
      } } }
    `,
  }))
  await page.route("https://openidconnect.googleapis.com/**", route => {
    authorized++
    return route.fulfill({ json: { sub: wrongAccount ? "A" : "B" } })
  })
  await page.route("https://www.googleapis.com/**", route => {
    const request = route.request()
    if (request.url().endsWith("/calendars")) return route.fulfill({ json: { id: "test@group.calendar.google.com" } })
    if (request.method() === "GET") return route.fulfill({ json: { id: event.id, status: "confirmed" } })
    expect(request.postDataJSON().id).toBe(event.id)
    inserts++
    return route.fulfill({ status: inserts === 1 ? 503 : inserts === 2 ? 200 : 409, json: {} })
  })
  await page.goto("/account")
  await page.getByText("Export calendar").click()
  await page.getByRole("button", { name: "Enable Google Calendar" }).click()
  const sync = page.getByRole("button", { name: "Sync with Google" })
  await expect(sync).toBeVisible()
  expect(authorized).toBe(0)
  await sync.click()
  await expect(page.getByText(/Choose the same Google account/)).toBeVisible()
  expect(inserts).toBe(0)
  wrongAccount = false
  await sync.click()
  await expect(page.getByText("Synced 1 finalized event.")).toBeVisible()
  expect(inserts).toBe(2)
  await sync.click()
  await expect.poll(() => inserts).toBe(3)
  await page.getByRole("button", { name: "Revoke Google access" }).click()
  await expect(page.getByText(/Permission revoked/)).toBeVisible()
  expect(calendar).toBeNull()
})

test("ranked choices persist and can be returned to equal priority", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const signIn = who => page.context().addCookies([{
    name: "__Host-slot-session", value: sessions[who], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await signIn("club")
  const response = await page.request.post("/api/rounds", { data: {
    organizer: "club", title: "Rank order", time_zone: "UTC", request_cutoff: "2035-06-01T09:00Z",
    proposal_expiry: "2035-06-01T12:00Z", assignments: ["A", "B", "C"].map(owner => ({ owner, slot: "S" + owner })),
  } })
  const path = "/rounds/" + (await response.json()).round_id
  await signIn("A")
  await page.goto(path)
  for (const name of ["SB", "SC"]) await page.getByRole("checkbox", { name }).check()
  const click = name => page.getByRole("button", { name, exact: true }).click({ timeout: 5000 })
  await click("Rank choices")
  await click("Move SC up")
  await click("Save choices")
  await expect(page.getByText("Choices saved.")).toBeVisible()
  await page.reload()
  await expect(page.locator(".ranking li").first()).toContainText("1. SC")
  await click("Give all choices equal priority")
  await click("Save choices")
  await expect(page.getByText("Choices saved.")).toBeVisible()
  expect((await (await page.request.get("/api" + path + "/me")).json()).ranks).toEqual({})
})

test("private pair offers can be countered and stale terms cannot be supported", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const headers = who => ({ Cookie: "__Host-slot-session=" + sessions[who] })
  const response = await page.request.post("/api/rounds", { headers: headers("club"), data: {
    organizer: "club", title: "Market", time_zone: "UTC", request_cutoff: "2036-01-01T09:00Z",
    proposal_expiry: "2036-01-01T12:00Z", assignments: ["A", "B", "C", "D"].map(owner => ({ owner, slot: "S" + owner })),
  } })
  const path = "/rounds/" + (await response.json()).round_id
  const market = "/api" + path + "/market"
  const read = async actor => (await page.request.get(market, { headers: headers(actor) })).json()
  const act = async (actor, data) => (await page.request.post(market, { headers: headers(actor), data })).status()
  const save = async (actor, accepts) => {
    const result = await page.request.put("/api" + path + "/me/preferences", { headers: headers(actor), data: { accepts } })
    expect(result.status()).toBe(204)
  }
  expect((await page.request.get(market, { headers: headers("club") })).status()).toBe(403)
  for (const [actor, accepts] of [["A", ["SB"]], ["B", ["SA", "SC"]], ["C", ["SA"]], ["D", ["SA"]]]) {
    await save(actor, accepts)
    if (actor !== "B") expect(await act(actor, { action: "join" })).toBe(204)
  }
  expect(await read("B")).toEqual({ joined: false })
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.B, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.goto(path)
  await page.getByText("Private exchange market").click({ timeout: 5000 })
  const click = name => page.getByRole("button", { name }).click({ timeout: 5000 })
  await click("Join market")
  await expect(page.getByText("Propose swap for SA")).toBeVisible()
  const [match] = (await read("A")).matches
  expect(Object.keys(match).sort()).toEqual(["listing", "slot"])
  expect(await act("A", { action: "offer", listing: match.listing })).toBe(204)
  const pair = (await read("A")).offers[0]
  expect((await read("D")).offers).toEqual([])
  expect(await act("D", { action: "support", offer: pair.id })).toBe(409)
  await click("Refresh market")
  await click(/Counter for SC/)
  await expect(page.getByText("1 of 3 interested")).toBeVisible()
  expect(await act("A", { action: "support", offer: pair.id })).toBe(409)
  const triple = (await read("C")).offers[0]
  expect(triple.slot).toBe("SA")
  for (const actor of ["A", "C"]) expect(await act(actor, { action: "support", offer: triple.id })).toBe(204)
  expect((await read("B")).offers[0].count).toBe(3)
  await save("C", [])
  expect(await act("B", { action: "support", offer: triple.id })).toBe(409)
  expect((await read("A")).offers).toEqual([])
})

test("organizer sees live coverage change without publishing or learning choices", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const result = await page.request.post("/api/rounds", { data: {
    organizer: "club", title: "Live matching", time_zone: "UTC",
    request_cutoff: "2036-01-01T09:00Z", proposal_expiry: "2036-01-01T12:00Z",
    assignments: ["A", "B", "C"].map(owner => ({ owner, slot: "S" + owner })),
  } })
  const path = "/rounds/" + (await result.json()).round_id
  const save = async (actor, target) => {
    const response = await page.request.put("/api" + path + "/me/preferences", {
      headers: { Cookie: "__Host-slot-session=" + sessions[actor] }, data: { accepts: [target] },
    })
    expect(response.status()).toBe(204)
  }
  await save("A", "SB")
  await save("B", "SC")
  await page.goto(path + "/manage")
  await expect(page.getByText(/0 of 3 could swap/)).toBeVisible()
  await save("B", "SA")
  await expect(page.getByText(/2 of 3 could swap/)).toBeVisible()
  await save("B", "SC")
  await save("C", "SA")
  await expect(page.getByText(/3 of 3 could swap/)).toBeVisible()
  const status = await (await page.request.get("/api" + path + "/status")).json()
  expect(status.phase).toBe("open")
  expect(status.exchanges).toEqual([])
  expect(JSON.stringify(status)).not.toMatch(/"accepts"|"ranks"|"offered_slot"/)
})

test("direct swap condition survives reload and prevents a triple", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const headers = actor => ({ Cookie: "__Host-slot-session=" + sessions[actor] })
  const result = await page.request.post("/api/rounds", { headers: headers("club"), data: {
    organizer: "club", title: "Direct only", time_zone: "UTC",
    request_cutoff: "2036-01-01T09:00Z", proposal_expiry: "2036-01-01T12:00Z",
    assignments: ["A", "B", "C"].map(owner => ({ owner, slot: "S" + owner })),
  } })
  const path = "/rounds/" + (await result.json()).round_id
  const coverage = async () => (await (await page.request.get("/api" + path + "/status", {
    headers: headers("club"),
  })).json()).projected_people
  for (const [actor, slot] of [["B", "SC"], ["C", "SA"]]) {
    const saved = await page.request.put("/api" + path + "/me/preferences", {
      headers: headers(actor), data: { accepts: [slot] },
    })
    expect(saved.status()).toBe(204)
  }
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.A, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.goto(path)
  await page.getByRole("checkbox", { name: "SB" }).check()
  const direct = page.getByRole("button", { name: /Direct swaps only/ })
  const save = async () => {
    await direct.click({ timeout: 5000 })
    await page.getByRole("button", { name: "Save choices" }).click({ timeout: 5000 })
    await expect(page.getByText("Choices saved.")).toBeVisible()
  }
  await save()
  await page.reload()
  await expect(direct).toHaveAttribute("aria-pressed", "true")
  expect(await coverage()).toBe(0)
  await save()
  expect(await coverage()).toBe(3)
})

test("a team round rejects a split roster and shows the student their group", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const signIn = actor => page.context().addCookies([{
    name: "__Host-slot-session", value: sessions[actor], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await signIn("club")
  await page.goto("/rounds/new")
  await page.getByLabel("Round name").fill("Group presentations")
  await page.getByLabel("Activity type").selectOption("presentation")
  await page.getByLabel("Request cutoff").fill("2036-01-01T09:00")
  await page.getByLabel("Response deadline").fill("2036-01-01T12:00")
  const click = name => page.getByRole("button", { name }).click({ timeout: 5000 })
  await click("Continue to participants")
  await page.getByLabel("Shared sessions").check()
  await page.getByLabel("Keep project teams together").check()
  for (const [i, actor] of ["A", "B", "C", "D"].entries()) {
    if (i > 1) await click("+ Add participant")
    await page.getByLabel("Roster ID " + (i + 1), { exact: true }).fill(actor)
    await page.getByLabel("Session " + (i + 1), { exact: true }).fill(i === 0 ? "AM" : "PM")
    await page.getByLabel("Team for row " + (i + 1)).fill(i < 2 ? "Red" : "Blue")
  }
  await click("Review round")
  await expect(page.getByText(/Row 2 must match/)).toBeVisible()
  await page.getByLabel("Session 2", { exact: true }).fill("AM")
  await click("Review round")
  await click("Create round")
  const link = page.getByRole("link", { name: "Manage round" })
  await expect(link).toBeVisible()
  const path = (await link.getAttribute("href")).replace(/\/manage$/, "")
  await signIn("A")
  await page.goto(path)
  await expect(page.getByText(/Team Red · 2 members/)).toBeVisible()
  await page.getByRole("checkbox", { name: /PM/ }).check()
  await click("Save choices")
  await expect(page.getByText("Choices saved.")).toBeVisible()
  expect((await page.request.post("/api" + path + "/market", { data: { action: "join" } })).status()).toBe(409)
})

test("an unmatched student can leave and rejoin before a replacement offer", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const headers = actor => ({ Cookie: "__Host-slot-session=" + sessions[actor] })
  const created = await page.request.post("/api/rounds", { headers: headers("club"), data: {
    title: "Waitlist", organizer: "club", time_zone: "UTC",
    request_cutoff: new Date(Date.now() + 5000).toISOString(),
    proposal_expiry: new Date(Date.now() + 120000).toISOString(),
    assignments: ["A", "B", "C"].map(owner => ({ owner, slot: owner })),
  } })
  expect(created.status()).toBe(201)
  const path = "/rounds/" + (await created.json()).round_id
  const api = "/api" + path
  for (const actor of ["A", "B", "C"]) {
    expect((await page.request.put(api + "/me/preferences", {
      headers: headers(actor), data: { accepts: actor === "A" ? ["B", "C"] : ["A"] },
    })).status()).toBe(204)
  }
  let plan
  await expect.poll(async () => {
    plan = await page.request.post(api + "/plan", { headers: headers("club") })
    return plan.status()
  }, { timeout: 12000 }).toBe(200)
  const { version } = await plan.json()
  expect((await page.request.post(api + "/publish", { headers: headers("club"), data: { version } })).status()).toBe(204)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.C, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.setViewportSize({ width: 375, height: 760 })
  await page.goto(path)
  await expect(page.getByText(/A swap was possible/)).toBeVisible()
  await expect(page.getByRole("heading", { name: "Your slot stays the same" })).toBeVisible()
  for (const name of ["Join waitlist", "Leave waitlist", "Join waitlist"]) {
    await page.getByRole("button", { name }).click()
  }
  await expect(page.getByText("You’re on the waitlist")).toBeVisible()
  await expect(page.getByText(/Queue position 1/)).toBeVisible()
  const { offer } = await (await page.request.get(api + "/me", { headers: headers("B") })).json()
  expect((await page.request.post("/api/proposals/" + offer.proposal_id + "/votes", {
    headers: headers("B"), data: { decision: "decline" },
  })).status()).toBe(204)
  await expect(page.getByText(/Earlier votes don’t count/)).toBeVisible({ timeout: 10000 })
  await expect(page.getByText(/A swap was possible/)).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Leave waitlist" })).toHaveCount(0)
})

test("a scheduled preview freezes once and waits for organizer publication", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const created = await page.request.post("/api/rounds", { data: {
    title: "Scheduled preview", organizer: "club", time_zone: "UTC",
    request_cutoff: new Date(Date.now() + 8000).toISOString(),
    proposal_expiry: new Date(Date.now() + 120000).toISOString(),
    assignments: ["A", "B"].map(owner => ({ owner, slot: owner })),
  } })
  expect(created.status()).toBe(201)
  const path = "/rounds/" + (await created.json()).round_id
  await page.goto(path + "/manage")
  for (const name of ["Schedule preview at cutoff", "Cancel scheduled preview", "Schedule preview at cutoff"]) {
    await page.getByRole("button", { name }).click()
  }
  await expect(page.getByText(/Preview scheduled for the request cutoff/)).toBeVisible()
  await expect(page.getByRole("button", { name: "Review frozen plan" })).toBeVisible({ timeout: 20000 })
  const status = await (await page.request.get("/api" + path + "/status")).json()
  expect(status.phase).toBe("frozen")
  expect(status.snapshot_version).toBe(1)
  expect(status.exchanges).toEqual([])
})

test("a signed-in student sees an assignment arrive through the private inbox", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.F, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const updates = []
  page.on("websocket", ws => {
    if (ws.url().endsWith("/events/inbox")) ws.on("framereceived", frame => updates.push(frame.payload))
  })
  await page.goto("/account")
  await expect.poll(() => updates.length).toBeGreaterThan(0)
  const created = await page.request.post("/api/rounds", {
    headers: { Cookie: "__Host-slot-session=" + sessions.club },
    data: {
      title: "Inbox arrival", organizer: "club", time_zone: "UTC",
      request_cutoff: "2036-01-01T09:00:00Z", proposal_expiry: "2036-01-01T12:00:00Z",
      assignments: [{ owner: "F", slot: "Morning" }, { owner: "E", slot: "Noon" }],
    },
  })
  expect(created.status()).toBe(201)
  await expect(page.locator(".notices").getByText(/Inbox arrival/)).toBeVisible({ timeout: 15000 })
  expect(updates.length).toBeGreaterThan(1)
  expect(updates.every(message => message === "refresh")).toBe(true)
})

test("semester report shows unmatched requests and hourly demand on mobile", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const org = await (await page.request.post("/api/organizations", { data: { name: "Analysis Lab" } })).json()
  const root = "/api/organizations/" + org.id
  const names = [..."ABCDEF"]
  for (const subject of names) {
    expect((await page.request.post(root + "/members", { data: { subject, role: "member" } })).status()).toBe(204)
  }
  const created = await page.request.post("/api/rounds", { data: {
    organization_id: org.id, organizer: "club", time_zone: "Asia/Kolkata", title: "Report sample",
    request_cutoff: new Date(Date.now() + 6000).toISOString(), proposal_expiry: new Date(Date.now() + 120000).toISOString(),
    assignments: names.map((owner, i) => ({ owner, slot: "seat" + i,
      starts_at: "2039-04-11T04:30:00Z", ends_at: "2039-04-11T05:30:00Z" })),
  } })
  expect(created.status()).toBe(201)
  const path = "/api/rounds/" + (await created.json()).round_id
  for (const [i, actor] of names.entries()) {
    expect((await page.request.put(path + "/me/preferences", {
      headers: { Cookie: "__Host-slot-session=" + sessions[actor] },
      data: { accepts: ["seat" + ((i + 1) % names.length)] },
    })).status()).toBe(204)
  }
  let plan
  await expect.poll(async () => {
    plan = await page.request.post(path + "/plan")
    return plan.status()
  }, { timeout: 15000 }).toBe(200)
  const { version } = await plan.json()
  expect((await page.request.post(path + "/publish", { data: { version } })).status()).toBe(204)
  await page.setViewportSize({ width: 375, height: 800 })
  await page.goto("/account/profile")
  const row = page.locator(".organizations > ul > li").filter({ hasText: "Analysis Lab" })
  await row.getByText("Semester reports").press("Enter")
  await expect(row.getByText("6 distinct students · 1 finalized round")).toBeVisible()
  await expect(row.locator(".report-line").filter({ hasText: "No compatible exchange" })).toContainText("6 of 6")
  await expect(row.getByRole("rowheader", { name: "10:00" })).toBeVisible()
  await expect(row.getByRole("cell", { name: "6 / 6" })).toHaveCount(2)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test("administrator creates a read-only key and revokes it from a mobile screen", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  const created = await page.request.post("/api/organizations", { data: { name: "Simulated Campus" } })
  expect(created.ok()).toBe(true)
  await page.setViewportSize({ width: 375, height: 800 })
  await page.goto("/account/profile")
  const row = page.locator(".organizations > ul > li").filter({ hasText: "Simulated Campus" })
  await row.getByText("API access").press("Enter")
  await row.getByLabel("Key name").fill("Registrar")
  await row.getByRole("button", { name: "Create API key" }).click()
  const field = row.getByLabel(/Copy this key now/)
  await expect(field).toBeVisible()
  const headers = { Authorization: "Bearer " + await field.inputValue() }
  await row.getByRole("button", { name: "Hide key" }).click()
  await expect(field).toHaveCount(0)
  expect((await page.request.get("/api/v1/rounds", { headers })).status()).toBe(200)
  expect((await page.request.get("/api/v1/reports", { headers })).status()).toBe(403)
  await row.getByRole("button", { name: "Revoke Registrar" }).click()
  await row.getByRole("button", { name: "Confirm revocation" }).click()
  await expect(row.getByText("Registrar", { exact: true })).toHaveCount(0)
  expect((await page.request.get("/api/v1/rounds", { headers })).status()).toBe(401)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const sample = await (await page.request.get("/api/v1/sandbox")).json()
  const preview = await page.request.post("/api/v1/sandbox/preview", { data: sample })
  expect((await preview.json()).best.proposed_people).toBe(6)
})

test("API documentation loads its schema and sandbox through the HTTPS proxy", async ({ request }) => {
  const docs = await request.get("/api/docs")
  expect(await docs.text()).toContain("url: '/api/openapi.json'")
  const schema = await (await request.get("/api/openapi.json")).json()
  expect(schema.servers[0].url).toBe("/api")
  expect(schema.paths["/v1/sandbox"].get).toBeDefined()
  const sample = await (await request.get(schema.servers[0].url + "/v1/sandbox")).json()
  expect(sample.participants).toHaveLength(6)
})

test("organizer imports 200 seats and checks the last assignment", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires isolated Compose test sessions")
  await page.context().addCookies([{
    name: "__Host-slot-session", value: JSON.parse(process.env.SLOT_TEST_SESSIONS).club,
    url: baseURL + "/", secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.goto("/rounds/new")
  await page.getByLabel("Round name").fill("Campus interviews")
  await page.getByLabel("Request cutoff").fill("2035-06-01T09:00")
  await page.getByLabel("Response deadline").fill("2035-06-01T12:00")
  await page.getByRole("button", { name: "Continue to participants" }).click()
  const rows = Array.from({ length: 200 }, (_, i) => "student-" + i + ",seat-" + i)
  await page.getByLabel("Import CSV").setInputFiles({
    name: "campus.csv", mimeType: "text/csv", buffer: Buffer.from(["owner,slot", ...rows].join("\n")),
  })
  await page.getByRole("button", { name: "Add to draft" }).click()
  await expect(page.getByRole("button", { name: "+ Add participant" })).toBeDisabled()
  await page.getByText("Review round", { exact: true }).click()
  await page.getByText("Create round", { exact: true }).click()
  await page.getByRole("link", { name: "Manage round" }).click()
  await page.getByText("View roster (200)").click()
  await page.getByLabel("Find roster ID or slot").fill("student-199")
  await expect(page.getByText("seat-199", { exact: true })).toBeVisible()
})

test("a signed-in visitor tries the live sample round and confirms a three-way swap", async ({ page, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  await page.context().addCookies([{
    name: "__Host-slot-session", value: sessions.F, url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  }])
  await page.goto("/account")
  await page.getByRole("button", { name: "Try a live sample round" }).click()
  await expect(page).toHaveURL(/\/rounds\/[0-9a-f-]{36}$/)
  await expect(page.getByText("Accept exchange")).toBeVisible()
  await page.getByText("Accept exchange").click()
  await page.getByRole("button", { name: "Confirm acceptance" }).click()
  await expect(page.getByText(/Exchange confirmed/)).toBeVisible()
})

test("a student claims a placeholder seat from an organizer's single-use join link", async ({ page, browser, baseURL }) => {
  test.skip(!process.env.SLOT_TEST_SESSIONS, "Requires disposable identities")
  const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
  const cookie = who => ({
    name: "__Host-slot-session", value: sessions[who], url: baseURL + "/",
    secure: true, httpOnly: true, sameSite: "Strict",
  })
  const club = { headers: { Cookie: "__Host-slot-session=" + sessions.club } }
  const created = await page.request.post("/api/rounds", { ...club, data: {
    title: "Join link round", organizer: "club", time_zone: "UTC",
    request_cutoff: "2036-01-01T09:00:00Z", proposal_expiry: "2036-01-01T12:00:00Z",
    assignments: [{ owner: "seat-one", slot: "Morning" }, { owner: "seat-two", slot: "Noon" }],
  } })
  expect(created.status()).toBe(201)
  const { round_id } = await created.json()
  const made = await page.request.post(`/api/rounds/${round_id}/join-links`, { ...club, data: { owner: "seat-one" } })
  expect(made.status()).toBe(201)
  const { code } = await made.json()
  await page.context().addCookies([cookie("F")])
  await page.goto("/join#" + code)
  await page.getByRole("button", { name: "Claim my slot" }).click()
  await expect(page).toHaveURL(new RegExp("/rounds/" + round_id + "$"))
  await expect(page.getByText(/Your current slot · Morning/)).toBeVisible()
  const again = await page.request.post("/api/rounds/join", { data: { code } })
  expect(again.status()).toBe(409)
})
