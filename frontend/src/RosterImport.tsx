import { api } from "./api"
import type { Assignment } from "./Roster"

function parseCsv(content: string): Assignment[] {
  const [first, ...lines] = content.trim().split(/\r?\n/)
  const header = first.split(",").map(value => value.trim().toLowerCase()).join(",")
  const timed = header === "owner,slot,starts_at,ends_at"
  if (!timed && header !== "owner,slot") throw new Error("Use owner,slot or owner,slot,starts_at,ends_at as the header.")
  if (!lines.length || lines.length > 200) throw new Error("Import between 1 and 200 people.")
  return lines.map((line, index) => {
    const fields: string[] = []
    const cell = /(?:\s*"((?:[^"]|"")*)"\s*|([^",]*)),/y
    const input = line + ","
    while (cell.lastIndex < input.length) {
      const match = cell.exec(input)
      if (!match) throw new Error(`Check quotes on line ${index + 2}.`)
      fields.push((match[1] ?? match[2]).replace(/""/g, '"').trim())
    }
    if (fields.length !== (timed ? 4 : 2)) throw new Error(`Line ${index + 2} has the wrong number of fields.`)
    const [owner, slot, starts_at, ends_at] = fields
    return timed ? { owner, slot, starts_at, ends_at } : { owner, slot }
  })
}

function validTime(value?: string | null) {
  if (!value || !/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(value)) return false
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return false
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16) === value
}

export async function readRoster(file: File, org?: string): Promise<Assignment[]> {
  if (file.size > 65536) throw new Error("Choose a file up to 64 KB.")
  const extension = file.name.split(".").pop()?.toLowerCase()
  let rows: Assignment[]
  if (extension === "xlsx") {
    const path = "/imports/excel" + (org ? "?organization_id=" + org : "")
    rows = await (await api(path, { method: "POST", body: file })).json()
  } else if (extension === "csv") {
    rows = parseCsv(await file.text())
  } else throw new Error("Choose a CSV or .xlsx file.")
  rows.forEach((row, index) => {
    if ("starts_at" in row && (!validTime(row.starts_at) || !validTime(row.ends_at))) {
      throw new Error(`Row ${index + 2} needs local dates in YYYY-MM-DDTHH:mm format.`)
    }
  })
  return rows
}

export function ImportPreview({ rows, setRows, issue, discard, apply }: {
  rows: Assignment[]; setRows: (items: Assignment[]) => void; issue?: string
  discard: () => void; apply: () => void
}) {
  const fields = rows[0].starts_at ? ["owner", "slot", "starts_at", "ends_at"] as const : ["owner", "slot"] as const
  return <section className="import-preview">
    <h3>Preview {rows.length} imported rows</h3>
    <p>Check the whole file before adding it to your draft. No round has been created.</p>
    {rows.map((row, i) => <div className="dates" key={i}>
      {fields.map(field => <label key={field}>
        {({ owner: "ID", slot: "Slot", starts_at: "Start", ends_at: "End" })[field]} · file row {i + 2}
        <input type={field.endsWith("_at") ? "datetime-local" : "text"} value={row[field] ?? ""}
          onChange={e => setRows(rows.map((item, j) => i === j ? { ...item, [field]: e.target.value } : item))} />
      </label>)}
    </div>)}
    {issue && <p role="alert">{issue}</p>}
    <div className="heading">
      <button type="button" onClick={discard}>Discard import</button>
      <button type="button" disabled={!!issue} onClick={apply}>Add to draft</button>
    </div>
  </section>
}
