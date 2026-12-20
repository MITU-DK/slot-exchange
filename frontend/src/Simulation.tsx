import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api } from "./api"
import { objectives } from "./RoundContext"
import { Cycle } from "./Comparison"

type Scenario = {
  objective: keyof typeof objectives
  people: number
  patterns: { groups: number; size: number; copies: number }[]
  mean_rank: number | null
  worst_rank: number | null
}

type Report = {
  total: number; teams: boolean; direct_people: number; scenarios: Scenario[]
  no_cycle: number | null; overlap: number | null
}

function Results({ report }: { report: Report }) {
  const [index, setIndex] = useState(0)
  const selected = report.scenarios[index]
  const unmatched = report.total - selected.people
  return <>
    <p>Direct swaps alone could help {report.direct_people} of {report.total}.
      Allowing three-way exchanges could help {selected.people}.</p>
    <label>When plans help the same number
      <select value={index} onChange={event => setIndex(Number(event.target.value))}>
        {report.scenarios.map((item, i) => <option key={item.objective} value={i}>
          {objectives[item.objective]}
        </option>)}
      </select>
    </label>
    <div aria-live="polite">
      <p>{[
        "Break ties by group size and roster ID.",
        "Minimize the sum of everyone’s choice ranks.",
        "Improve the lowest-ranked outcome first, then the next lowest.",
      ][index]}</p>
      {selected.mean_rank !== null ? <p>Average rank {selected.mean_rank} · Worst rank {selected.worst_rank}.
        Equal choices count as rank 1.</p> : selected.people > 0 &&
        <p>Rank summaries are hidden for fewer than five matches.</p>}
      {selected.patterns.map(({ groups, size, copies }) =>
        <div className="simulation-cycle" key={groups + "-" + size}>
          <Cycle members={["1", "2", "3"].slice(0, groups)} />
          <span>{copies} × {groups === 2 ? "direct swap" : "three-way rotation"}
            {report.teams && <> · {size} per team</>}</span>
        </div>)}
      {selected.people > 0 && <p>Each number represents {report.teams ? "a team" : "a person"} taking
        the next slot in the loop.</p>}
      {unmatched > 0 && <p>{unmatched} of {report.total} would keep their slots. {report.no_cycle !== null
        ? <>{report.no_cycle} have no feasible exchange. {report.overlap} could only join overlapping exchanges.</>
        : "There may be no compatible loop, or loops may need the same person. Small groups are hidden."}</p>}
    </div>
  </>
}

export function Simulation({ id }: { id: string }) {
  const [open, setOpen] = useState(false)
  const query = useQuery({
    queryKey: ["simulation", id], enabled: open, retry: false, gcTime: 0,
    queryFn: async ({ signal }): Promise<Report> =>
      (await api("/rounds/" + id + "/simulation", { signal })).json(),
  })
  return <details className="panel review simulation" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>What if we changed the matching rules?</summary>
    <p>Read-only comparison using current choices and conflicts. It ignores market interest
      and leaves the publication plan unchanged.</p>
    {query.isFetching ? <p role="status">Comparing plans…</p> :
      query.error ? <p role="alert">{query.error.message} <button onClick={() => query.refetch()}>Retry</button></p> :
      query.data && <Results report={query.data} />}
  </details>
}
