import { createRequire } from "node:module"
import { test, expect } from "playwright/test"

const axe = createRequire(import.meta.url).resolve("axe-core/axe.min.js")

async function violations(page) {
  if (!await page.evaluate(() => !!window.axe)) await page.addScriptTag({ path: axe })
  return page.evaluate(async () => {
    const report = await window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    })
    return report.violations.map(rule => ({
      rule: rule.id, count: rule.nodes.length, first: rule.nodes[0].target,
      problem: rule.nodes[0].failureSummary,
    }))
  })
}

test("keyboard navigation and accessibility checks on narrow and wide screens", async ({ page, baseURL }) => {
  test.setTimeout(90000)
  const failures = []
  async function check(path, ready) {
    await page.goto(path)
    await expect(page.locator("main")).toBeVisible()
    await expect(ready).toBeVisible()
    await page.keyboard.press("Tab")
    await expect(page.getByRole("link", { name: "Skip to content" }), path).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.locator("main")).toBeFocused()
    const issues = await violations(page)
    if (issues.length) failures.push({ path, width: page.viewportSize().width, issues })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 820 })
    await check("/", page.getByRole("heading", { name: "How it works" }))
    await check("/demo", page.getByText("6 of 6 proposed"))
    await check("/demo/participant", page.getByRole("button", { name: "Find my swap" }))
    await check("/privacy", page.getByRole("heading", { name: "Privacy" }))
    await check("/no-such-page", page.getByRole("heading", { name: "Page not found" }))
  }
  if (process.env.SLOT_TEST_SESSIONS) {
    const sessions = JSON.parse(process.env.SLOT_TEST_SESSIONS)
    await page.context().addCookies([{
      name: "__Host-slot-session", value: sessions.club, url: baseURL + "/",
      secure: true, httpOnly: true, sameSite: "Strict",
    }])
    for (const width of [375, 1280]) {
      await page.setViewportSize({ width, height: 812 })
      for (const view of ["requests", "offers", "history"]) {
        await check("/account/" + view, page.locator(".exchange-nav [aria-current=page] span"))
      }
    }
    await page.setViewportSize({ width: 375, height: 812 })
    await check("/account/profile", page.getByLabel("Organization name"))
    await check("/rounds/new", page.getByLabel("Round name"))
  }
  expect(failures).toEqual([])
})

test("HTTPS responses protect private pages and reject anonymous campus requests", async ({ request }) => {
  const response = await request.get("/api/v1/rounds")
  expect(response.status()).toBe(401)
  expect(response.headers()["www-authenticate"]).toBe("Bearer")
  expect(response.headers()["x-content-type-options"]).toBe("nosniff")
  expect(response.headers()["content-security-policy"]).toContain("frame-ancestors 'none'")
  // Google's sign-in button reads the site origin from the referrer. "no-referrer" makes it answer "origin not allowed".
  expect(response.headers()["referrer-policy"]).toBe("strict-origin-when-cross-origin")
  expect((await request.get("/api/rounds")).status()).toBe(401)
})

test("organizer can review a 200-seat plan and leave both confirmations by keyboard", async ({ page }) => {
  const slots = Array.from({ length: 200 }, (_, i) => "Seat " + (i + 1))
  const pairs = Array.from({ length: 100 }, (_, i) => slots.slice(i * 2, i * 2 + 2))
  const path = "/rounds/00000000-0000-0000-0000-000000000001"
  const writes = []
  await page.routeWebSocket("**/events/status", () => {})
  await page.route("**/api/**", route => {
    const url = new URL(route.request().url()).pathname
    if (url === "/api/auth/session") return route.fulfill({ json: { subject: "club", can_create: true } })
    if (url.endsWith("/status")) return route.fulfill({ json: {
      title: "Placement interviews", phase: "frozen", publication_window: "ready", participating: 200,
      assignments: slots.map((slot, i) => ({ slot, owner: "student-" + i })),
      time_zone: "Asia/Kolkata", request_cutoff: "2035-06-01T09:00Z", proposal_expiry: "2035-06-01T12:00Z",
      exchanges: [], finalized: false,
    } })
    if (url.endsWith("/plan")) return route.fulfill({ json: {
      version: 1, published: false, greedy_count: 198, greedy_slot_cycles: pairs.slice(1),
      slot_cycles: pairs, stop: "proved", upper_bound: 200,
    } })
    if (route.request().method() !== "GET") writes.push(url)
    return route.fulfill({ json: [] })
  })
  const button = name => page.getByRole("button", { name, exact: true })
  for (const width of [320, 1200]) {
    await page.setViewportSize({ width, height: 820 })
    await page.goto(path + "/manage")
    await button("Cancel round").focus()
    await page.keyboard.press("Enter")
    await expect(button("Keep round")).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(button("Cancel round")).toBeFocused()
    await button("Review frozen plan").focus()
    await page.keyboard.press("Enter")
    const heading = page.getByRole("heading", { name: "Review matches" })
    await expect(heading).toBeFocused()
    await expect(heading).toHaveAccessibleDescription(/Version 1.*optimal/)
    await page.keyboard.press("Tab")
    await expect(page.getByRole("link", { name: "Skip to publication controls" })).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.getByRole("group", { name: "Publication controls" })).toBeFocused()
    await page.keyboard.press("Tab")
    await expect(button("Reload plan")).toBeFocused()
    await page.keyboard.press("Tab")
    await expect(button("Publish plan")).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(button("Cancel")).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(button("Publish plan")).toBeFocused()
    const explorer = page.locator(".exchange-explorer")
    await explorer.locator("summary").click()
    await explorer.getByLabel("Strategy").selectOption("baseline")
    await expect(explorer.getByRole("status")).toContainText("No offer for Seat 1")
    await explorer.getByLabel("Strategy").selectOption("selected")
    await explorer.getByRole("button", { name: "2. Seat 2 → 1" }).click()
    await expect(explorer.getByRole("status")).toContainText("holder of Seat 2 would receive Seat 1")
    await page.locator(".plan-changes summary").click()
    await expect(page.getByRole("columnheader", { name: "Original" })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  expect(writes).toEqual([])
})

test("organizer page passes the accessibility checks while choices are collected", async ({ page }) => {
  const path = "/rounds/00000000-0000-0000-0000-000000000003"
  await page.routeWebSocket("**/events/status", () => {})
  await page.route("**/api/**", route => {
    const url = new URL(route.request().url()).pathname
    if (url === "/api/auth/session") return route.fulfill({ json: { subject: "club", can_create: true } })
    if (url.endsWith("/status")) return route.fulfill({ json: {
      title: "Placement interviews", phase: "open", publication_window: "collecting", participating: 6,
      projected_people: 6, projected_upper_bound: 6,
      assignments: ["S1", "S2", "S3", "S4", "S5", "S6"].map((slot, i) => ({ slot, owner: "student-" + i })),
      time_zone: "UTC", request_cutoff: "2035-06-01T09:00Z", proposal_expiry: "2035-06-01T12:00Z",
      exchanges: [], finalized: false,
    } })
    return route.fulfill({ json: [] })
  })
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 820 })
    await page.goto(path + "/manage")
    await expect(page.getByText("6 of 6 could swap with the current choices.")).toBeVisible()
    expect(await violations(page), "width " + width).toEqual([])
  }
})

test("student keeps ranked choices and retries a vote by keyboard after service errors", async ({ page }) => {
  const path = "/rounds/00000000-0000-0000-0000-000000000002"
  const round = {
    title: "Campus interviews", editable: true, slot: "Morning", accepts: [],
    available: ["Noon", "Afternoon", ...Array.from({ length: 197 }, (_, i) => "Slot " + i)],
    time_zone: "UTC", request_cutoff: "2035-01-01T10:00Z",
  }
  const saves = [], votes = []
  await page.routeWebSocket("**/events/me", () => {})
  await page.route("**/api/**", async route => {
    const request = route.request()
    const url = new URL(request.url()).pathname
    if (url.endsWith("/session")) return route.fulfill({ json: { subject: "A" } })
    if (url.endsWith("/me")) return route.fulfill({ json: round })
    if (url.endsWith("/preferences")) {
      saves.push(request.postDataJSON())
      if (saves.length === 1) return route.fulfill({ status: 503, json: { detail: "Save interrupted" } })
      Object.assign(round, request.postDataJSON())
    } else if (url.endsWith("/votes")) {
      votes.push(request.postDataJSON())
      if (votes.length === 1) return route.fulfill({ status: 503, json: { detail: "Vote interrupted" } })
      round.offer.decision = "accept"
    } else return route.abort()
    return route.fulfill({ status: 204 })
  })
  const button = name => page.getByRole("button", { name, exact: true })
  const enter = name => button(name).press("Enter")
  const tab = () => page.keyboard.press("Tab")
  await page.setViewportSize({ width: 320, height: 810 })
  await page.goto(path)
  await enter("Select all")
  await expect(button("Select all")).toBeFocused()
  await expect(button("Select all")).toBeDisabled()
  await enter("Undo changes")
  await expect(page.getByText("0 selected")).toBeFocused()
  await page.getByLabel("Noon", { exact: true }).press("Space")
  await tab()
  await page.keyboard.press("Space")
  await page.getByRole("link", { name: "Skip to selection and save" }).press("Enter")
  await expect(page.getByText(/2 selected/)).toBeFocused()
  await enter("Rank choices")
  await enter("Move Afternoon up")
  await expect(page.getByText("1. Afternoon")).toBeFocused()
  await enter("Save choices")
  await expect(page.getByRole("heading", { name: "Save interrupted" })).toBeFocused()
  expect(await violations(page)).toEqual([])
  await tab()
  await expect(button("Save choices")).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(page.getByRole("heading", { name: "Choices saved." })).toBeFocused()
  expect(saves).toHaveLength(2)
  expect(saves[1]).toEqual(saves[0])
  expect(saves[1].ranks).toEqual({ Afternoon: 1, Noon: 2 })

  round.published = true
  round.editable = false
  round.offer = { proposal_id: "one", state: "pending", offered_slot: "Afternoon",
    decision: null, remaining: 1, expires_at: "2035-01-01T11:00Z" }
  await page.reload()
  await enter("Decline exchange")
  await expect(page.getByRole("heading", { name: "Decline this exchange?" }))
    .toHaveAccessibleDescription(/cancels the exchange for everyone/)
  await tab()
  await page.keyboard.press("Enter")
  await expect(button("Decline exchange")).toBeFocused()
  expect(votes).toHaveLength(0)
  await enter("Accept exchange")
  await expect(page.getByRole("heading", { name: "Confirm acceptance?" }))
    .toHaveAccessibleDescription(/Morning until everyone accepts.*Afternoon/)
  await expect(button("Confirm acceptance")).toHaveAccessibleDescription(/until everyone accepts/)
  await enter("Confirm acceptance")
  await expect(page.getByRole("heading", { name: "Vote interrupted" })).toBeFocused()
  expect(await violations(page)).toEqual([])
  await tab()
  await expect(button("Cancel")).toBeFocused()
  await tab()
  await expect(button("Confirm acceptance")).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(page.getByRole("heading", { name: /Waiting for 1 more response/ })).toBeFocused()
  expect(votes).toEqual([{ decision: "accept" }, { decision: "accept" }])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test("student rehearsal keeps the original time after a decline and confirms a retry", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 })
  await page.goto("/")
  if (process.env.SLOT_SAMPLE_ONLY === "1") {
    await expect(page.getByRole("link", { name: "Try as a student" })).toBeVisible()
    await expect(page.locator('a[href^="/account"]')).toHaveCount(0)
  } else {
    await expect(page.getByRole("link", { name: /View my rounds/ })).toHaveAttribute("href", "/account")
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.getByRole("link", { name: "Try as a student" }).click()
  const press = name => page.getByRole("button", { name, exact: true }).click()
  for (const outcome of ["Someone declines", "Everyone accepts"]) {
    await page.getByLabel("10:00", { exact: true }).check()
    await press("Find my swap")
    await press("Accept exchange")
    await expect(page.getByText("Your current slot · 09:00")).toBeVisible()
    await press(outcome)
    const slot = outcome === "Someone declines" ? "09:00" : "10:00"
    await expect(page.getByText("Your current slot · " + slot)).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await press("Start over")
  }
})
