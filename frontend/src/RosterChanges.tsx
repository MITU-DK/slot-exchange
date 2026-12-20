import type { Assignment } from "./Roster"

function describe(row: Assignment) {
  const prefix = row.team ? row.team + " · " : ""
  return prefix + (row.starts_at && row.ends_at
    ? row.slot + " · " + row.starts_at.replace("T", " ") + " – " + row.ends_at.replace("T", " ")
    : row.slot)
}

export function RosterChanges({ before, after }: { before: Assignment[]; after: Assignment[] }) {
  const previous = new Map(before.map(row => [row.owner, describe(row)]))
  const current = new Map(after.map(row => [row.owner, describe(row)]))
  const changes: string[] = []
  for (const [owner, slot] of previous) {
    if (!current.has(owner)) changes.push("Removed " + owner + " · " + slot)
    else if (current.get(owner) !== slot) changes.push(owner + " · " + slot + " → " + current.get(owner))
  }
  for (const [owner, slot] of current) {
    if (!previous.has(owner)) changes.push("Added " + owner + " · " + slot)
  }
  return <section className="changes">
    <h3>Changes since last review</h3>
    {changes.length ? <ul>{changes.map(change => <li key={change}>{change}</li>)}</ul> : <p>No roster changes.</p>}
  </section>
}
