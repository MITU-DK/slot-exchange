import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api } from "./api"
import { objectives, type Objective } from "./RoundContext"
import "./analytics.css"

type Share = { count: number; total: number }
type Counts = Record<string, Share>
type Term = {
  semester: string | null
  rounds: number
  students: number
  participation: Counts | null
  proposals: Counts | null
  unmatched: Counts | null
  satisfaction: Counts | null
  confirmation: { seconds: number; proposals: number } | null
  demand: Counts
  capacity: Counts
  comparison: { objective: Objective; rounds: number; baseline: Share; selected: Share }[]
  top_slots: { title: string; slot: string; requests: Share }[]
}

const names: Record<string, string> = {
  requested: "Requested a change", no_request: "No request",
  confirmed: "Confirmed", declined: "Declined", expired: "Expired", invalidated: "Invalidated",
  filtered: "No eligible choices", no_cycle: "No compatible exchange", overlap: "Overlapping exchanges",
  unknown: "Reason unavailable", first: "First choice", other: "Other ranked choice", unranked: "Unranked",
}

function ratio(value: Share) {
  return value.count + " of " + value.total + " (" + Math.round(value.count / value.total * 100) + "%)"
}

function Distribution({ title, values }: { title: string; values: Counts | null }) {
  return <section>
    <h4>{title}</h4>
    {!values ? <p>Too few observations to report.</p> : Object.entries(values).map(([key, share]) =>
      <div className="report-line" key={key}>
        <span>{names[key]}</span>
        <span>{ratio(share)}</span>
        <div aria-hidden="true"><div style={{ width: 100 * share.count / share.total + "%" }} /></div>
      </div>)}
  </section>
}

function HeatCell({ share }: { share?: Share }) {
  if (!share) return <td aria-label="Hidden or empty">—</td>
  const intensity = share.count / share.total
  return <td style={{ backgroundColor: "rgba(16, 100, 95, " + (.06 + .84 * intensity) + ")",
    color: intensity >= .6 ? "white" : "#102333" }}>{share.count} / {share.total}</td>
}

function Hours({ term }: { term: Term }) {
  const hours = [...new Set([...Object.keys(term.demand), ...Object.keys(term.capacity)])].sort((a, b) => +a - +b)
  return <section>
    <h4>Demand and seats by local start hour</h4>
    {!hours.length ? <p>No reportable scheduled hours.</p> : <>
      <table aria-label="Demand and seats by hour">
        <thead><tr><th>Hour</th><th>Requests</th><th>Seats</th></tr></thead>
        <tbody>{hours.map(hour => <tr key={hour}>
          <th scope="row">{hour.padStart(2, "0")}:00</th>
          <HeatCell share={term.demand[hour]} /><HeatCell share={term.capacity[hour]} />
        </tr>)}</tbody>
      </table>
      <p>Requests count each student once per round and hour, out of everyone requesting timed slots.
        Seats are out of all timed seats. Darker cells show larger shares. A dash means empty or hidden.</p>
    </>}
  </section>
}

function label(term: Term) {
  return term.semester ? "Semester " + term.semester : "No semester assigned"
}

function Report({ terms }: { terms: Term[] }) {
  const [selected, select] = useState(0)
  const term = terms[selected] ?? terms[0]
  return <>
    <p>Finalized rounds, most recent semester activity first. Choose a row for details.</p>
    <div role="group" aria-label="Confirmed proposals by semester">
      {terms.map((item, i) => <button type="button" key={item.semester ?? ""}
        onClick={() => select(i)} aria-pressed={item === term}>
        <strong>{label(item)}</strong>
        <span>{item.proposals ? ratio(item.proposals.confirmed) + " confirmed" : "Confirmation rate hidden"}</span>
      </button>)}
    </div>
    <h3>{label(term)}</h3>
    <p>{term.students} distinct students · {term.rounds} finalized {term.rounds === 1 ? "round" : "rounds"}</p>
    <Distribution title="Participation by assignment" values={term.participation} />
    <Distribution title="Proposals, including replacements" values={term.proposals} />
    {term.confirmation && <p>Average time to confirm · {term.confirmation.seconds} seconds
      across {term.confirmation.proposals} confirmed proposals.</p>}
    <Distribution title="Requests unmatched at initial planning" values={term.unmatched} />
    <Distribution title="Choices received by confirmed participants" values={term.satisfaction} />
    <section>
      <h4>Initial offers by matching priority</h4>
      <p>Compare coverage against pairs first on the same rosters. Replacement offers are excluded.</p>
      {term.comparison?.length ? term.comparison.map(item => <div className="strategy" key={item.objective}>
        <strong>{objectives[item.objective]} · {item.rounds} {item.rounds === 1 ? "round" : "rounds"}</strong>
        <p>Selected plan · {ratio(item.selected)}</p>
        <p>Pairs first · {ratio(item.baseline)}</p>
      </div>) : <p>No reportable comparisons.</p>}
    </section>
    <section>
      <h4>Most requested slots</h4>
      <p>Up to ten slots, ranked by distinct students per round. A shared session counts once per student.</p>
      {term.top_slots?.length ? <ol>{term.top_slots.map((item, i) => <li className="strategy" key={i}>
        <strong>{i + 1}. {item.slot} · {item.title}</strong>
        <p>{ratio(item.requests)} requested this slot</p>
      </li>)}</ol> : <p>No reportable slots.</p>}
    </section>
    <Hours term={term} />
  </>
}

export function Analytics({ org }: { org: string }) {
  const [open, setOpen] = useState(false)
  const query = useQuery({
    queryKey: ["analytics", org], enabled: open, gcTime: 0, retry: false,
    queryFn: async ({ signal }): Promise<Term[]> =>
      (await api("/organizations/" + org + "/analytics", { signal })).json(),
  })
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Semester reports</summary>
    {open && <div className="semester-report">
      {query.error ? <p role="alert">{query.error.message}</p> :
        query.isPending ? <p role="status">Loading results…</p> :
        query.data.length ? <Report terms={query.data} /> : <p>No reportable semesters yet.</p>}
      <p>Reports require at least five distinct students. Small groups and their breakdowns are hidden.</p>
      <button disabled={query.isFetching} onClick={() => query.refetch()}>Refresh report</button>
    </div>}
  </details>
}
