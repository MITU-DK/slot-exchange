import { useId } from "react"
import type { Participant, Proposal } from "./preview"

export function Cycle({ members, active }: { members: string[]; active?: string }) {
  const arrow = useId()
  const pair = members.length === 2
  const points = pair ? [[26, 40], [146, 40]] : [[86, 24], [146, 100], [26, 100]]
  const edges = pair
    ? ["M46 30 Q86 2 126 30", "M126 50 Q86 78 46 50"]
    : ["M103 36 Q127 51 138 77", "M124 104 Q86 115 49 104", "M34 79 Q45 51 68 37"]

  return <svg viewBox={pair ? "0 0 172 80" : "0 0 172 124"} aria-hidden="true">
    <defs>
      <marker id={arrow} markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
        <path d="M1 1 L6 4 L1 7" fill="none" stroke="currentColor" strokeWidth="1.4" />
      </marker>
    </defs>
    {edges.map((d, i) => <path key={d} d={d} fill="none" stroke="currentColor"
      strokeWidth="1.8" opacity={active && members[i] !== active ? .38 : 1}
      markerEnd={`url(#${arrow})`} />)}
    {members.map((id, i) => <g key={id} transform={`translate(${points[i]})`}>
      {active === id && <circle r="22" stroke="currentColor" fill="none" />}
      <circle r="17" fill="currentColor" />
      <text textAnchor="middle" y="5" fill="#142333" fontSize="15" fontWeight="700">{id}</text>
    </g>)}
  </svg>
}

type View = { rows: Participant[]; list: boolean; active?: string }

function Plan({ title, plan, rows, list, active }: View & { title: string; plan: Proposal }) {
  const slots = new Map(rows.map(p => [p.owner, p.slot]))
  return <section className="plan">
    <div className="heading">
      <h3>{title}</h3>
      <strong>{plan.proposed_people} of {rows.length} proposed</strong>
    </div>
    {!plan.cycles.length ? <p className="empty">No exchanges possible</p> : <>
      {!list && <div className="diagram">
        {plan.cycles.map(c => <Cycle key={c[0]} members={c} active={active} />)}
      </div>}
      <ul className={list ? "moves" : "sr-only"}>
        {plan.cycles.flatMap(c => c.map((person, i) =>
          <li key={person} className={active === person ? "active" : undefined}>
            {person} takes {slots.get(c[(i + 1) % c.length])} from {c[(i + 1) % c.length]}
          </li>))}
      </ul>
    </>}
  </section>
}

export function Comparison({ greedy, best, toggleList, ...view }: View & {
  greedy: Proposal; best: Proposal; toggleList: () => void
}) {
  const gain = best.proposed_people - greedy.proposed_people
  const blockingPair = greedy.cycles.find(pair => pair.length === 2 &&
    best.cycles.filter(cycle => cycle.some(owner => pair.includes(owner))).length === 2)
  return <>
    <div className="heading">
      <h2>Proposed swaps</h2>
      <button onClick={toggleList}>{view.list ? "Show diagram" : "Show list"}</button>
    </div>
    <Plan title="Pairs first" plan={greedy} {...view} />
    <Plan title="Optimal" plan={best} {...view} />
    {!view.list && best.proposed_people > 0 && <p className="legend">A → B means A takes B’s current slot.</p>}
    <div className="summary" aria-live="polite">
      <b>{gain ? `The optimal plan includes ${gain} more ${gain === 1 ? "person" : "people"}.` :
        best.proposed_people ? "Both plans include the same number of people." : "No matching choices yet."}</b>
      {gain > 0 && blockingPair && <p>
        Pairing {blockingPair[0]} with {blockingPair[1]} blocks two separate exchanges.
      </p>}
      {!best.proposed_people && <p>Try selecting each other’s times for two people.</p>}
    </div>
  </>
}
