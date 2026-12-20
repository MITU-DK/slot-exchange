import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import sample from "../../examples/round.json"
import { Comparison } from "./Comparison"
import { preview, times } from "./preview"

const initial = sample.participants

export function Demo() {
  const [rows, setRows] = useState(initial)
  const [hovered, setHovered] = useState<string>()
  const [focused, setFocused] = useState<string>()
  const [list, setList] = useState(false)
  const result = useQuery({
    queryKey: ["preview", rows],
    queryFn: ({ signal }) => preview(rows, signal),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })

  function toggle(owner: string, slot: string) {
    setRows(current => current.map(row => {
      if (row.owner !== owner) return row
      const accepts = row.accepts.includes(slot)
        ? row.accepts.filter(id => id !== slot)
        : [...row.accepts, slot]
      return { ...row, accepts }
    }))
  }

  return (
    <main id="main-content" tabIndex={-1} className="wrap">
      <div className="heading">
        <h1>Mock interview swaps</h1>
        <a href="/demo/participant">Try as a participant →</a>
      </div>
      <p>Try different times and compare the proposals. Everyone keeps their slot until their group agrees.</p>
      <div className="workspace">
        <section className="panel schedule">
          <div className="heading">
            <h2>Availability</h2>
            <button onClick={() => setRows(initial)}>
              <svg width="16" height="16" viewBox="0 0 20 20" aria-hidden="true" fill="none"
                stroke="currentColor" strokeWidth="1.7"><path d="M2 3v6h6M3 9a7 7 0 1 1 1 5"/></svg>
              Reset sample
            </button>
          </div>
          <p>Select times each person would take. Leave a row blank to opt out.</p>
          <table aria-label="Acceptable slots by participant">
            <thead><tr><th scope="col">Person<span>Current time</span></th>
              {rows.map(({slot}, i) => <th key={slot} scope="col">
                {times[i]}<span>{slot}</span>
              </th>)}
            </tr></thead>
            <tbody>{rows.map((row, i) => <tr key={row.owner}
              onMouseEnter={() => setHovered(row.owner)} onMouseLeave={() => setHovered(undefined)}
              onFocus={() => setFocused(row.owner)} onBlur={() => setFocused(undefined)}>
              <th scope="row"><b>{row.owner}</b><span>{times[i]}</span></th>
              {rows.map(({slot}, j) => <td key={slot}>
                {slot === row.slot ? <span className="own" aria-label="Current slot">—</span> :
                  <label>
                    <input type="checkbox" aria-label={`${row.owner} accepts ${slot}`}
                      aria-description={times[j]} checked={row.accepts.includes(slot)}
                      onChange={() => toggle(row.owner, slot)} />
                    <span aria-hidden="true" />
                  </label>}
              </td>)}
            </tr>)}</tbody>
          </table>
          <div className="heading actions">
            <span>{rows.filter(row => row.accepts.length).length} of {rows.length} participating</span>
            <button onClick={() => setRows(rows.map(row => ({ ...row, accepts: [] })))}>
              Clear choices
            </button>
          </div>
        </section>
        <section className="panel results" aria-label="Results" aria-busy={result.isFetching}>
          {result.isPending ? <p role="status">Calculating plans…</p> :
            result.isError ? <div role="alert">
              <h2>Couldn’t load plans</h2>
              <p>{result.error.message}</p>
              <button onClick={() => result.refetch()}>Retry</button>
            </div> :
            <Comparison rows={rows} greedy={result.data.pairs_first} best={result.data.best}
              active={hovered ?? focused} list={list} toggleList={() => setList(!list)} />}
        </section>
      </div>
    </main>
  )
}
