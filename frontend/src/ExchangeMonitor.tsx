import { useState } from "react"
import { api } from "./api"
import { type Progress } from "./Roster"
import "./monitor.css"

function ScheduleDownload({ id }: { id: string }) {
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  async function download() {
    setError("")
    setBusy(true)
    try {
      const response = await api("/rounds/" + id + "/schedule.csv")
      const href = URL.createObjectURL(await response.blob())
      const link = document.createElement("a")
      link.href = href
      link.download = "schedule-" + id + ".csv"
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(href), 30000)
    } catch (e) {
      setError(e instanceof Error ? e.message : "Download failed. Try again.")
    } finally {
      setBusy(false)
    }
  }
  return <>
    <button className="primary" onClick={download} disabled={busy}>
      {busy ? "Preparing CSV…" : "Download final CSV"}
    </button>
    {error && <p role="alert">{error}</p>}
  </>
}

export function ExchangeMonitor({ id, data, refresh, fetching }: {
  id: string; data: Progress; refresh: () => void; fetching: boolean
}) {
  const [pendingOnly, setPendingOnly] = useState(false)
  const [search, setSearch] = useState("")
  const [order, setOrder] = useState("number")
  const pending = data.exchanges.filter(e => e.state === "pending")
  const changed = data.exchanges.filter(e => e.state === "confirmed").flatMap(e => e.slots).length
  const remaining = pending.reduce((n, e) => n + e.slots.length - e.responses, 0)
  const term = search.trim().toLowerCase()
  const visible = (pendingOnly && !data.finalized ? pending : data.exchanges).filter(exchange =>
    [String(exchange.number), exchange.state, ...exchange.slots].some(value => value.toLowerCase().includes(term)))
  visible.sort((a, b) => {
    if (order === "state") return a.state.localeCompare(b.state) || a.number - b.number
    if (order === "remaining") {
      const outstanding = (e: typeof a) => e.state === "pending" ? e.slots.length - e.responses : 0
      return outstanding(b) - outstanding(a) || a.number - b.number
    }
    return order === "newest" ? b.number - a.number : a.number - b.number
  })
  return <section className="panel monitor">
    <div className="heading">
      <h2>{data.finalized ? "Final schedule" : "Exchange progress"}</h2>
      {data.finalized && data.staff_role !== "faculty" ? <ScheduleDownload id={id} /> :
        <button onClick={refresh} disabled={fetching}>Refresh status</button>}
    </div>
    <p role="status">{data.finalized
      ? `${changed} of ${data.assignments.length} participants changed slots.`
      : remaining ? `Waiting for ${remaining} more response${remaining === 1 ? "" : "s"}.`
      : "Finalizing assignments."}</p>
    {!data.finalized && data.exchanges.length > 1 && <div className="round-filters" role="group" aria-label="Show exchanges">
      <button aria-pressed={!pendingOnly} onClick={() => setPendingOnly(false)}>All ({data.exchanges.length})</button>
      <button aria-pressed={pendingOnly} onClick={() => setPendingOnly(true)}>Pending ({pending.length})</button>
    </div>}
    {data.exchanges.length > 1 && <div className="monitor-tools">
      <input type="search" aria-label="Find exchange" placeholder="Number, status or slot"
        value={search} onChange={e => setSearch(e.target.value)} />
      <select className="list-order" aria-label="Sort exchanges" value={order} onChange={e => setOrder(e.target.value)}>
        <option value="number">Exchange number</option>
        <option value="newest">Highest number first</option>
        <option value="state">Status</option>
        <option value="remaining">Most replies needed</option>
      </select>
    </div>}
    {data.exchanges.length > 0 && !visible.length && <p role="status">
      {pendingOnly && !pending.length && !data.finalized ? "No pending exchanges." : "No matching exchanges."}
    </p>}
    {data.exchanges.length ? <ol>
      {visible.map(exchange => <li key={exchange.number} data-state={exchange.state}>
        <div>
          <h3>Exchange {exchange.number} · {exchange.state}</h3>
          {exchange.replaces && <p>Replaces exchange {exchange.replaces}. All votes start over.</p>}
          <p>Original slots · {exchange.slots.join(", ")}</p>
        </div>
        <div className="responses">
          <span>{exchange.responses} of {exchange.slots.length} responded</span>
          <progress aria-label={`Exchange ${exchange.number} responses`} value={exchange.responses} max={exchange.slots.length} />
        </div>
      </li>)}
    </ol> : <p>No offers were issued. All original slots are unchanged.</p>}
  </section>
}
