import { api } from "./api"

type Entry = {
  id: string; title: string; venue: string; slot: string; starts_at: string; ends_at: string
}
export type Calendar = {
  subject: string
  events: Entry[]
  client_id: string | null
  calendar_id: string | null
}

type Grant = { access_token?: string; error?: string }
export type GoogleOAuth = {
  initTokenClient: (options: {
    client_id: string; scope: string; include_granted_scopes: boolean
    callback: (result: Grant) => void; error_callback: () => void
  }) => { requestAccessToken: () => void }
  revoke: (token: string, callback: (result: { successful: boolean }) => void) => void
}

const base = "https://www.googleapis.com/calendar/v3/calendars"
const scope = "https://www.googleapis.com/auth/calendar.app.created"

export async function loadOAuth() {
  if (window.google?.accounts.oauth2) return
  await new Promise<void>((resolve, reject) => {
    const script = document.createElement("script")
    script.src = "https://accounts.google.com/gsi/client"
    script.onload = () => window.google?.accounts.oauth2 ? resolve() : reject(new Error("Google authorization is unavailable."))
    script.onerror = () => reject(new Error("Could not load Google authorization."))
    document.head.appendChild(script)
  })
}

async function authorize(oauth: GoogleOAuth, client: string, subject: string) {
  const token = await new Promise<string>((resolve, reject) => {
    const cancel = () => reject(new Error("Calendar permission was not granted."))
    oauth.initTokenClient({
      client_id: client, scope: "openid " + scope, include_granted_scopes: false,
      callback: grant => grant.access_token ? resolve(grant.access_token) : cancel(),
      error_callback: cancel,
    }).requestAccessToken()
  })
  const info = await fetch("https://openidconnect.googleapis.com/v1/userinfo", {
    headers: { Authorization: "Bearer " + token }, cache: "no-store",
  })
  if (!info.ok || (await info.json()).sub !== subject) throw new Error("Choose the same Google account you used to sign in.")
  return token
}

async function insertEvent(path: string, token: string, item: Entry) {
  const headers = { Authorization: "Bearer " + token, "Content-Type": "application/json" }
  const body = JSON.stringify({
    id: item.id, summary: item.title, location: item.venue, description: item.slot,
    start: { dateTime: item.starts_at }, end: { dateTime: item.ends_at }, visibility: "private",
  })
  for (let attempt = 0; attempt < 3; attempt++) {
    const result = await fetch(path, { method: "POST", headers, body, signal: AbortSignal.timeout(15000) })
      .catch(() => null)
    if (result?.ok) return
    if (result?.status === 409) {
      const existing = await fetch(path + "/" + item.id, { headers })
      if (existing.ok && (await existing.json()).status !== "cancelled") return
      throw new Error("A calendar event was removed or changed. Check your Google Calendar.")
    }
    if (result?.status === 401) throw new Error("Calendar permission expired. Authorize again to retry.")
    const reason = result?.status === 403 ? (await result.json()).error?.errors?.[0]?.reason : ""
    const transient = !result || result.status === 429 || result.status >= 500 ||
      ["rateLimitExceeded", "userRateLimitExceeded"].includes(reason)
    if (!transient || attempt === 2) throw new Error("Sync stopped. Retry to add any missing events.")
    await new Promise(resolve => setTimeout(resolve, 1000 * 2 ** attempt + Math.random() * 300))
  }
}

export async function googleAction(calendar: Calendar, disconnect: boolean, progress: (text: string) => void) {
  const oauth = window.google?.accounts.oauth2
  if (!oauth || !calendar.client_id) throw new Error("Google Calendar is unavailable.")
  const token = await authorize(oauth, calendar.client_id, calendar.subject)
  const current: Calendar = await (await api("/calendar")).json()
  if (current.subject !== calendar.subject) throw new Error("Account changed. Refresh and try again.")
  if (disconnect) {
    await new Promise<void>((resolve, reject) => oauth.revoke(token, result =>
      result.successful ? resolve() : reject(new Error("Revocation failed. Check your Google account permissions."))))
    await api("/calendar/destination", { method: "DELETE" })
    return "Permission revoked. Existing events remain in Google Calendar."
  }
  if (current.events.length === 0) throw new Error("No finalized events are available.")
  let id = current.calendar_id
  if (!id) {
    const response = await fetch(base, {
      method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: JSON.stringify({ summary: "Slot Exchange" }),
    })
    if (!response.ok) throw new Error("Could not create the Slot Exchange calendar.")
    id = (await response.json()).id as string
    await api("/calendar/destination", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ calendar_id: id }),
    })
  }
  for (const [i, event] of current.events.entries()) {
    progress(`Syncing event ${i + 1} of ${current.events.length}…`)
    await insertEvent(base + "/" + encodeURIComponent(id) + "/events", token, event)
  }
  return `Synced ${current.events.length} finalized event${current.events.length === 1 ? "" : "s"}.`
}
