import type { Interval } from "./Timetable"
import { SlotTime } from "./Timetable"

type Change = { session: string; on: string; move_to: string }
export type Rules = { weeks: number; holidays: string[]; changes: Change[] }
export type Calendar = Record<string, Interval[]>

export function WeeklyLabs({ rules, setRules, sessions }: {
  rules: Rules; setRules: (rules: Rules) => void; sessions: string[]
}) {
  const { weeks, holidays, changes } = rules
  return <fieldset>
    <legend>Weekly labs</legend>
    <label>Number of weeks, including the first
      <input type="number" required min="1" max="52" value={weeks || ""}
        onChange={e => setRules({ ...rules, weeks: Number(e.target.value) })} />
    </label>
    {weeks > 1 && <>
      <p>Each lab repeats at its original local time. A holiday skips all labs starting that day.</p>
      {holidays.map((date, i) => <div className="dates" key={i}>
        <label>Holiday {i + 1}<input type="date" required value={date}
          onChange={e => setRules({ ...rules, holidays: holidays.map((v, j) => i === j ? e.target.value : v) })} /></label>
        <button type="button" onClick={() => setRules({ ...rules, holidays: holidays.filter((_, j) => i !== j) })}>
          Remove holiday {i + 1}</button>
      </div>)}
      <button type="button" onClick={() => setRules({ ...rules, holidays: [...holidays, ""] })}>Add holiday</button>
      {changes.map((change, i) => {
        const update = (patch: Partial<Change>) => setRules({
          ...rules, changes: changes.map((value, j) => i === j ? { ...value, ...patch } : value),
        })
        return <fieldset key={i}>
          <legend>Change {i + 1}</legend>
          <label>Lab session<select required value={change.session} onChange={e => update({ session: e.target.value })}>
            <option value="">Choose a session</option>
            {sessions.map(name => <option key={name}>{name}</option>)}
          </select></label>
          <div className="dates">
            <label>Original date<input type="date" required value={change.on} onChange={e => update({ on: e.target.value })} /></label>
            <label>New start (leave blank to skip)<input type="datetime-local" value={change.move_to}
              onChange={e => update({ move_to: e.target.value })} /></label>
          </div>
          <button type="button" onClick={() => setRules({ ...rules, changes: changes.filter((_, j) => i !== j) })}>
            Remove change {i + 1}</button>
        </fieldset>
      })}
      <button type="button" onClick={() => setRules({
        ...rules, changes: [...changes, { session: "", on: "", move_to: "" }],
      })}>Change one meeting</button>
    </>}
  </fieldset>
}

export function LabDates({ calendar, zone }: { calendar: Calendar; zone: string }) {
  return <section aria-label="Lab dates">
    <h3>Scheduled meetings</h3>
    {Object.entries(calendar).map(([label, dates]) => <details key={label}>
      <summary>{label} · {dates.length} {dates.length === 1 ? "meeting" : "meetings"}</summary>
      {dates.map(date => <SlotTime key={date.starts_at} item={date} zone={zone} />)}
    </details>)}
  </section>
}
