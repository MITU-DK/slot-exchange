import { JoinLinks } from "./JoinLinks"
import { SlotTime, type Interval } from "./Timetable"
import { RoundContext, type RoundDetails } from "./RoundContext"
import { useState } from "react"

export type Assignment = Interval & { team?: string; session_name?: string; owner: string; slot: string }

const compare = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" })

export function Roster({ rows, zone, search = "" }: { rows: Assignment[]; zone?: string; search?: string }) {
  const [order, setOrder] = useState("")
  const term = search.trim().toLowerCase()
  const sorted = rows.filter(({ owner, slot, team, session_name }) =>
    [owner, slot, team, session_name].some(value => value?.toLowerCase().includes(term)))
  if (order) {
    const direction = order.endsWith("-desc") ? -1 : 1
    sorted.sort((a, b) => {
      if (order.startsWith("time")) {
        if (!a.starts_at || !b.starts_at) return Number(!!b.starts_at) - Number(!!a.starts_at)
        return direction * (Date.parse(a.starts_at) - Date.parse(b.starts_at))
      }
      const key = order.startsWith("owner") ? "owner" : "slot"
      return direction * compare.compare(a[key], b[key])
    })
  }
  return <>
    <select className="list-order" aria-label="Sort roster" value={order} onChange={e => setOrder(e.target.value)}>
      <option value="">Original order</option>
      <option value="owner">Roster ID · ascending</option>
      <option value="owner-desc">Roster ID · descending</option>
      <option value="slot">Slot · ascending</option>
      <option value="slot-desc">Slot · descending</option>
      {rows.some(row => row.starts_at) && <>
        <option value="time">Earliest first</option>
        <option value="time-desc">Latest first</option>
      </>}
    </select>
    {sorted.length ? <div className="roster-list">
      <div><b>Roster ID</b><b>Assigned slot</b></div>
      {sorted.map(row => <div key={row.owner}><code>{row.owner}{row.team && <small className="slot-time">Team · {row.team}</small>}</code><span>{row.slot}<SlotTime item={row} zone={zone} /></span></div>)}
    </div> : <p role="status">No matching assignments.</p>}
  </>
}

export type Progress = RoundDetails & {
  staff_role?: "owner" | "faculty" | "coordinator"
  publication_window: "collecting" | "ready" | "expired"
  phase: string
  finalized: boolean
  exchanges: { number: number; replaces?: number; state: string; slots: string[]; responses: number }[]
  title: string
  assignments: Assignment[]
  participating: number
  requires_faculty?: boolean
  approved?: boolean
  preview_job?: { state: string; generation: number; attempts: number } | null
  snapshot_version?: number
  review_slots?: string[][] | null
  projected_people?: number | null
  projected_upper_bound?: number | null
  request_cutoff: string
  proposal_expiry: string
  time_zone: string
}

export function Invitation({ id }: { id: string }) {
  const url = window.location.origin + "/rounds/" + id
  const [notice, setNotice] = useState("")
  async function copy() {
    try {
      await window.navigator.clipboard.writeText(url)
      setNotice("Participant link copied.")
    } catch {
      setNotice("Copy the address from the participant link above.")
    }
  }
  return <div className="invite">
    <h3>Participant link</h3>
    <p>Only assigned accounts can open their slots.</p>
    <div className="heading"><a href={url} title={url}>Open participant page</a><button onClick={copy}>Copy link</button></div>
    <p role="status">{notice}</p>
  </div>
}

export function RoundHeader({ data, frozen }: { data: Progress; frozen: boolean }) {
  const expired = data.publication_window === "expired" && data.phase !== "published"
  const stage = data.finalized ? 3 : data.phase === "published" ? 2 :
    data.publication_window === "collecting" ? 0 : 1
  return <div className="round-header">
    <h1>{data.title}</h1>
    <RoundContext details={data} />
    {data.phase === "cancelled" ? <p>Round cancelled</p> : expired ? <p>Closed without publication</p> :
      <ol aria-label="Round progress">
        {["Collect choices", frozen ? "Review plan" : "Match slots", "Collect votes", "Final schedule"].map((label, i) =>
          <li key={label} aria-current={i === stage ? "step" : undefined} className={i < stage ? "complete" : ""}>
            <span aria-hidden="true">{i < stage ? "✓" : i + 1}</span>{label}
          </li>)}
      </ol>}
  </div>
}

export function RoundRoster({ id, data }: { id: string; data: Progress }) {
  const [search, setSearch] = useState("")
  const format = (date: string) => new Date(date).toLocaleString(undefined, {
    timeZone: data.time_zone, dateStyle: "medium", timeStyle: "short",
  })
  return <aside className="panel roster-panel" aria-label="Round details">
    {data.phase !== "cancelled" && <>
    <h2>Deadlines</h2>
    <p>{data.time_zone}</p>
    <dl>
      <dt>Request cutoff</dt>
      <dd><time dateTime={data.request_cutoff}>{format(data.request_cutoff)}</time></dd>
      <dt>Response deadline</dt>
      <dd><time dateTime={data.proposal_expiry}>{format(data.proposal_expiry)}</time></dd>
    </dl>
    </>}
    {(!data.staff_role || data.staff_role === "owner") && data.phase !== "cancelled" && !data.finalized && data.publication_window !== "expired" && <Invitation id={id} />}
    {(!data.staff_role || data.staff_role === "owner") && data.phase === "open" && data.publication_window !== "expired" && data.assignments.length > 0 &&
      <JoinLinks id={id} owners={data.assignments.map(row => row.owner)} />}
    <details>
      <summary>{data.finalized ? "View final assignments" : `View roster (${data.assignments.length})`}</summary>
      <input type="search" aria-label="Find roster ID or slot" placeholder="Find roster ID or slot"
        value={search} onChange={event => setSearch(event.target.value)} />
      <Roster rows={data.assignments} zone={data.time_zone} search={search} />
    </details>
  </aside>
}
