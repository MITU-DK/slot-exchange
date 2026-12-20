import { useState } from "react"
import { Cycle } from "./Comparison"

function indexPlan(groups: string[][]) {
  return new Map(groups.flatMap(group => group.map(slot => [slot, group] as const)))
}

export function ExchangeExplorer({ selected, baseline }: { selected: string[][]; baseline: string[][] | null }) {
  const [slot, setSlot] = useState("")
  const [compare, setCompare] = useState(false)
  const chosen = indexPlan(selected)
  const pairs = indexPlan(baseline ?? [])
  const slots = [...new Set([...chosen.keys(), ...pairs.keys()])].sort((a, b) =>
    a.localeCompare(b, undefined, { numeric: true }))
  if (!slots.length) return null
  const active = slots.includes(slot) ? slot : slots[0]
  const group = (compare && baseline ? pairs : chosen).get(active)
  const index = group?.indexOf(active) ?? -1
  const nodes = group?.map((_, i) => String(i + 1)) ?? []
  return <details className="exchange-explorer">
    <summary>Explore slot movements</summary>
    <div className="explorer-fields">
      <label>Original slot<select value={active} onChange={e => setSlot(e.target.value)}>
        {slots.map(item => <option key={item}>{item}</option>)}
      </select></label>
      {baseline && <label>Strategy<select value={compare ? "baseline" : "selected"}
        onChange={e => setCompare(e.target.value === "baseline")}>
        <option value="selected">Selected plan</option>
        <option value="baseline">Pairs first</option>
      </select></label>}
    </div>
    <p role="status">{group
      ? <>The holder of <b>{active}</b> would receive <b>{group[(index + 1) % group.length]}</b>.</>
      : <>No offer for {active} in this plan.</>}</p>
    {group && <>
      <p>Each arrow points to the slot received. Choose a number to follow its move.</p>
      <div className="explorer-cycle">
        {group.length <= 3 && <Cycle members={nodes} active={nodes[index]} />}
        <div className="explorer-nodes">
          {group.map((item, i) => <button type="button" key={item} aria-pressed={item === active}
            onClick={() => setSlot(item)}>{i + 1}. {item} → {nodes[(i + 1) % group.length]}</button>)}
        </div>
      </div>
    </>}
  </details>
}
