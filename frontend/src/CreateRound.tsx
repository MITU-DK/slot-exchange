import { ImportPreview, readRoster } from "./RosterImport"
import { Bookmark, Templates } from "./RoundTemplates"
import { RosterChanges } from "./RosterChanges"
import { LabDates, WeeklyLabs, type Calendar, type Rules } from "./WeeklyLabs"
import { sectionName, useSections } from "./Sections"
import { objectives, objectiveHelp, type Objective, activityTypes, RoundContext, type RoundDetails } from "./RoundContext"
import { useEffect, useRef, useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { api } from "./api"
import { Invitation, Roster, type Assignment } from "./Roster"

function displayTime(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

const blank = (): Assignment => ({ owner: "", slot: "" })
const limit = 200
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone

function assignSeats(rows: Assignment[]) {
  const counts = new Map<string, number>()
  return rows.map(row => {
    const seat = (counts.get(row.slot) ?? 0) + 1
    counts.set(row.slot, seat)
    return { ...row, session_name: row.slot, slot: row.slot + " · Seat " + seat }
  })
}

function validate(rows: Assignment[], shared: boolean, minimum = 2) {
  const owners = new Set<string>()
  const slots = new Set<string>()
  const sessions = new Map<string, Assignment>()
  for (const [index, { owner, slot }] of rows.entries()) {
    if (!owner || !slot) return `Row ${index + 1} needs a roster ID and a slot.`
    if (owners.has(owner)) return `Row ${index + 1} repeats a roster ID.`
    if (shared) {
      if (slot.length > 100) return "Session names can be up to 100 characters."
      const first = sessions.get(slot.toLowerCase())
      const row = rows[index]
      if (first && (first.slot !== slot || first.starts_at !== row.starts_at || first.ends_at !== row.ends_at)) {
        return `Row ${index + 1} must use the same session name and times as the other seats.`
      }
      sessions.set(slot.toLowerCase(), row)
    }
    if (!shared && slots.has(slot)) return `Row ${index + 1} repeats a slot.`
    owners.add(owner)
    slots.add(slot)
  }
  if (rows.length < minimum) return "Add at least two participants."
}

function Steps({ step }: { step: number }) {
  return <ol className="create-steps" aria-label="Create round">
    {["Details", "Participants", "Review"].map((name, i) =>
      <li key={name} aria-current={i === step ? "step" : undefined}>{i + 1}. {name}</li>)}
  </ol>
}

export function CreateRound({ subject, organization }: { subject: string; organization?: { id: string; name: string } }) {
  const sections = useSections(organization?.id)
  const [approval, setApproval] = useState(false)
  const [sectionId, setSectionId] = useState("")
  const academic = sections.data?.find(item => item.id === sectionId)
  const ownerLabel = organization ? "Email or roster ID" : "Roster ID"
  const [details, setDetails] = useState<RoundDetails>({ objective: "satisfaction", activity_type: "interview", venue: "", instructions: "" })
  const [title, setTitle] = useState("")
  const [cutoff, setCutoff] = useState("")
  const [expiry, setExpiry] = useState("")
  const minutes = (Date.parse(expiry) - Date.parse(cutoff)) / 60000
  const [teams, setTeams] = useState(false)
  const [shared, setShared] = useState(false)
  const [rules, setRules] = useState<Rules>({ weeks: 1, holidays: [], changes: [] })
  const [timed, setTimed] = useState(false)
  const [rows, setRows] = useState([blank(), blank()])
  const seats = shared ? assignSeats(rows) : rows
  const [error, setError] = useState("")
  const [step, setStep] = useState(0)
  const [before, setBefore] = useState<Assignment[]>()
  const panel = useRef<HTMLHeadingElement>(null)
  const previousStep = useRef(step)
  useEffect(() => {
    if (previousStep.current !== step) panel.current?.focus()
    previousStep.current = step
  }, [step])
  const [batch, setBatch] = useState<Assignment[]>([])
  const [reading, setReading] = useState(false)
  const repeating = details.activity_type === "lab" && timed && rules.weeks > 1
  function payload(input: Assignment[]) {
    return {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...details, requires_faculty: !!sectionId && approval, section_id: sectionId || undefined, organization_id: organization?.id, title: title.trim(),
        organizer: subject, time_zone: zone,
        request_cutoff: new Date(cutoff).toISOString(), proposal_expiry: new Date(expiry).toISOString(),
        weekly: repeating ? {
          ...rules, changes: rules.changes.map(change => ({
            ...change, move_to: change.move_to ? new Date(change.move_to).toISOString() : null,
          })),
        } : undefined,
        assignments: timed ? input.map(row => ({
          ...row, starts_at: new Date(row.starts_at!).toISOString(), ends_at: new Date(row.ends_at!).toISOString(),
        })) : input,
      }),
    }
  }
  const dates = useMutation({
    retry: false, gcTime: 0,
    mutationFn: async (input: Assignment[]): Promise<Calendar> =>
      (await api("/rounds/meetings", payload(input))).json(),
    onSuccess: () => setStep(2),
  })
  const create = useMutation({
    retry: false,
    mutationFn: async (): Promise<{ round_id: string }> => (await api("/rounds", payload(seats))).json(),
  })

  const existing = rows.filter(row => row.owner.trim() || row.slot.trim() || row.starts_at || row.ends_at)
  const combined = [...existing, ...batch.map(item => ({ ...item, owner: item.owner.trim(), slot: item.slot.trim() }))]
  const importIssue = !batch.length ? undefined : validate(combined, shared, 1) ||
    (batch.some(item => item.starts_at != null &&
      (!(Date.parse(item.starts_at) >= Date.parse(expiry)) || !(Date.parse(item.ends_at ?? "") > Date.parse(item.starts_at))))
      ? "Check imported times. Start after the deadline and end after the start." : undefined)

  async function importFile(file: File) {
    setReading(true)
    setError("")
    try {
      const incoming = await readRoster(file, organization?.id)
      if (existing.length + incoming.length > limit) throw new Error("A round can have at most 200 people.")
      setBatch(incoming)
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t read the file.")
    } finally {
      setReading(false)
    }
  }

  function next() {
    if (reading || batch.length) return
    if (!title.trim()) return setError("Name this round.")
    if (!(Date.parse(cutoff) > Date.now())) return setError("Choose a future request cutoff.")
    if (!(Date.parse(expiry) > Date.parse(cutoff))) return setError("The response deadline must follow the cutoff.")
    setError("")
    if (step === 0) return setStep(1)
    const cleaned = rows.map(row => ({
      owner: row.owner.trim(), slot: row.slot.trim(),
      ...(timed ? { starts_at: row.starts_at, ends_at: row.ends_at } : {}),
      ...(teams ? { team: row.team?.trim() } : {}),
    }))
    if (teams) {
      const sessions = new Map<string, string>()
      for (const [index, row] of cleaned.entries()) {
        if (!row.team) return setError(`Row ${index + 1} needs a team name.`)
        const key = row.team.toLowerCase()
        const value = JSON.stringify([row.team, row.slot])
        if (sessions.has(key) && sessions.get(key) !== value) {
          return setError(`Row ${index + 1} must match its team’s name and session.`)
        }
        sessions.set(key, value)
      }
      if (sessions.size < 2) return setError("Enter at least two teams.")
    }
    const issue = validate(cleaned, shared)
    if (issue) return setError(issue)
    if (timed) {
      for (const [index, row] of rows.entries()) {
        const start = Date.parse(row.starts_at ?? "")
        const end = Date.parse(row.ends_at ?? "")
        if (!(start >= Date.parse(expiry))) return setError(`Row ${index + 1} must start at or after the response deadline.`)
        if (!(end > start)) return setError(`Row ${index + 1} must end after it starts.`)
      }
    }
    setRows(cleaned)
    setError("")
    if (repeating) dates.mutate(shared ? assignSeats(cleaned) : cleaned)
    else setStep(2)
  }

  if (create.data) return <section className="panel roster-panel">
    <h2>{title} is open</h2>
    <p>{rows.length} participants assigned. Share this link with them to collect choices.</p>
    <Invitation id={create.data.round_id} />
    <p>Reuse the event details and slot options without saving names, assignments or dates in the template.</p>
    <Bookmark id={create.data.round_id} />
    <a className="primary" href={`/rounds/${create.data.round_id}/manage`}>Manage round</a>
  </section>

  if (step === 2) return <section className="panel roster-panel">
    <Steps step={step} />
    <h2 ref={panel} tabIndex={-1}>Review {title}</h2>
    {before && <RosterChanges before={before} after={seats} />}
    {organization && <p>Organization · {organization.name}</p>}
    <RoundContext details={{ ...details, academic }} />
    {sectionId && approval && <p>Faculty approval required before publication.</p>}
    <p>Request cutoff · {displayTime(cutoff)} ({zone})</p>
    <p>Response deadline · {displayTime(expiry)} ({zone})</p>
    {repeating && dates.data && <LabDates calendar={dates.data} zone={zone} />}
    <Roster rows={seats.map(row => {
      const first = dates.data?.[row.session_name ?? row.slot]?.[0]
      return repeating && first ? { ...row, ...first } : row
    })} zone={zone} />
    <p>Creating this round locks these {rows.length} assignments and opens requests immediately.</p>
    {create.error && <p role="alert">{create.error.message}</p>}
    <div className="heading">
      <button disabled={create.isPending} onClick={() => { create.reset(); dates.reset(); setBefore(seats); setStep(1) }}>Edit participants</button>
      <button className="primary" disabled={create.isPending} onClick={() => create.mutate()}>
        {create.isPending ? "Creating…" : "Create round"}
      </button>
    </div>
  </section>

  if (dates.isPending) return <p role="status">Checking lab dates…</p>
  return <form key={step} className="panel create-round" onSubmit={event => { event.preventDefault(); next() }}>
    <Steps step={step} />
    <h2 ref={panel} tabIndex={-1}>{step === 0 ? "Event details" : "Participants for " + title}</h2>
    {step === 0 ? <>
    <Templates org={organization?.id} apply={item => {
      setTitle(item.title)
      setSectionId(item.section_id ?? "")
      setApproval(!!item.requires_faculty)
      setDetails({ objective: item.objective ?? "satisfaction", activity_type: item.activity_type, instructions: item.instructions, venue: item.venue })
      setTeams(item.teams)
      setShared(item.shared)
      setTimed(item.timed)
      setError("")
    }} />
    {organization && <p>Organization · <strong>{organization.name}</strong>. Only members can be assigned slots.</p>}
    {organization && sections.error && <p role="alert">{sections.error.message} <button type="button" onClick={() => sections.refetch()}>Retry</button></p>}
    {!!sections.data?.length && <label className="section-picker">Academic section
      <select value={sectionId} onChange={event => setSectionId(event.target.value)}>
        <option value="">No specific section</option>
        {sections.data.map(item => <option key={item.id} value={item.id}>{sectionName(item)}</option>)}
      </select>
    </label>}
    {sectionId && <>
      <label className="slot-toggle"><input type="checkbox" checked={approval}
        onChange={event => setApproval(event.target.checked)} /> Require faculty approval</label>
      <p>A faculty member assigned to this section who is not participating must approve the frozen plan.</p>
    </>}
    <label>Round name<input required maxLength={100} placeholder="Placement interviews" value={title}
      onChange={e => setTitle(e.target.value)} /></label>
    <div className="dates">
      <label>Activity type<select value={details.activity_type}
        onChange={e => setDetails({ ...details, activity_type: e.target.value as RoundDetails["activity_type"] })}>
        {Object.entries(activityTypes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>Venue (optional)<input maxLength={120} placeholder="Room or meeting platform" value={details.venue}
        onChange={e => setDetails({ ...details, venue: e.target.value })} /></label>
    </div>
    <label>Participant instructions (optional)<textarea maxLength={600} rows={2}
      placeholder="What to bring or how to check in" value={details.instructions}
      onChange={e => setDetails({ ...details, instructions: e.target.value })} /></label>
    <label>Matching priority
      <select value={details.objective} aria-describedby="objective-help"
        onChange={e => setDetails({ ...details, objective: e.target.value as Objective })}>
        {Object.entries(objectives).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select>
    </label>
    <p id="objective-help" aria-live="polite">Maximize participation first. {objectiveHelp[details.objective ?? "satisfaction"]} Mutual market support breaks remaining ties. This rule is fixed when you open the round.</p>
    <section className="request-window">
      <h3>Deadlines · {zone}</h3>
      <p>Choices lock at the cutoff. Review and publish the plan before participants can respond.</p>
      <div className="dates">
      <label>Request cutoff<input type="datetime-local" required value={cutoff} onChange={e => setCutoff(e.target.value)} /></label>
      <label>Response deadline<input type="datetime-local" required value={expiry} onChange={e => setExpiry(e.target.value)} /></label>
      </div>
      <p role="status">{minutes > 0
        ? [Math.floor(minutes / 60) && Math.floor(minutes / 60) + "h", minutes % 60 && minutes % 60 + "m"]
          .filter(Boolean).join(" ") + " for review, publication and responses."
        : minutes <= 0 ? "The response deadline must follow the cutoff." : "Allow time for everyone to reply."}</p>
    </section>
    </> : <>
    {batch.length ? <ImportPreview rows={batch} setRows={setBatch} issue={importIssue}
      discard={() => setBatch([])} apply={() => {
        if (batch[0].starts_at) setTimed(true)
        setRows(combined)
        setBatch([])
      }} /> : <fieldset disabled={reading}>
      <legend>Participants · {rows.length} / {limit}</legend>
      <label className="slot-toggle"><input type="checkbox" checked={shared}
        onChange={e => { setShared(e.target.checked); if (!e.target.checked) setTeams(false) }} /> Shared sessions</label>
      {shared && <label className="slot-toggle"><input type="checkbox" checked={teams}
        onChange={e => setTeams(e.target.checked)} /> Keep project teams together</label>}
      {teams && <p>Give each teammate the same team name and session. Only equal-sized teams can trade.
        Everyone must agree to the new session.</p>}
      <p>{shared ? "Repeat the session name for each assigned person. Each row adds one occupied seat." :
        "Each participant needs a unique slot."}</p>
      <p>{organization ? "Use the email each member joined with or their roster ID." : "Enter each person’s roster ID and current slot."}</p>
      <details className="templates"><summary>CSV and Excel format</summary>
        <p>Use one sheet with <code>owner,slot</code>. For bulk scheduling, add <code>starts_at,ends_at</code>.
          Use local times like 2035-08-02T09:30 ({zone}). Keep IDs as text.</p>
        <p>Up to 200 rows and 64 KB. Excel files are sent to the server for preview and discarded.</p>
      </details>
      <input aria-label="Import CSV or Excel" type="file" accept=".csv,.xlsx,text/csv" onChange={e => {
        const file = e.target.files?.[0]
        e.target.value = ""
        if (file) void importFile(file)
      }} />
      <label className="slot-toggle"><input type="checkbox" checked={timed}
        onChange={e => setTimed(e.target.checked)} /> Add slot times ({zone})</label>
      <div className="entry"><b>{ownerLabel}</b><b>{shared ? "Session" : "Assigned slot"}</b></div>
      {rows.map((row, i) => <div key={i} className={timed ? "slot-fields" : undefined}>
        <div className="entry">
        {(["owner", "slot"] as const).map(key =>
          <input key={key} aria-label={`${key === "owner" ? ownerLabel : shared ? "Session" : "Slot"} ${i + 1}`}
            value={row[key]} onChange={e => setRows(rows.map((item, j) =>
              i === j ? { ...item, [key]: e.target.value } : item))} />)}
        <button type="button" aria-label={`Remove row ${i + 1}`} onClick={() => setRows(rows.filter((_, j) => i !== j))}>×</button>
        </div>
        {teams && <label>Team for row {i + 1}<input required maxLength={80} value={row.team ?? ""}
          onChange={e => setRows(rows.map((item, j) => i === j ? { ...item, team: e.target.value } : item))} /></label>}
        {timed && <div className="dates">
          {(["starts_at", "ends_at"] as const).map(key => <label key={key}>
            {key === "starts_at" ? "Starts" : "Ends"} · row {i + 1}
            <input type="datetime-local" required value={row[key] ?? ""}
              onChange={e => setRows(rows.map((item, j) =>
                i === j ? { ...item, [key]: e.target.value } : item))} />
          </label>)}
        </div>}
      </div>)}
      <button type="button" disabled={rows.length >= limit} onClick={() => setRows([...rows, blank()])}>+ Add participant</button>
    </fieldset>}
    {reading && <p role="status">Reading file…</p>}
    {!batch.length && timed && details.activity_type === "lab" && <WeeklyLabs rules={rules} setRules={setRules}
      sessions={[...new Set(rows.map(row => row.slot.trim()).filter(Boolean))]} />}
    </>}
    {dates.error && <p role="alert">{dates.error.message}</p>}
    {error && <p role="alert">{error}</p>}
    {!batch.length && <div className="heading">{step === 0 ? <a href={organization ? "/account/profile" : "/account"}>Cancel</a> :
      <button type="button" disabled={reading} onClick={() => { dates.reset(); setError(""); setStep(0) }}>Back to details</button>}
      <button type="submit" className="primary" disabled={reading}>{step === 0 ? "Continue to participants" : "Review round"}</button>
    </div>}
  </form>
}
