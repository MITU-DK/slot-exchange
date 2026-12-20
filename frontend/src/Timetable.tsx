import { useState } from "react"

export type Interval = { starts_at?: string | null; ends_at?: string | null; extra?: Interval[] | null }
type Event = Interval & {
  id: string; title: string; time_zone: string; slot: string | null; venue?: string; phase: string
}

export function SlotTime({ item, zone }: { item?: Interval; zone?: string }) {
  if (!item?.starts_at || !item.ends_at) return null
  const format = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: zone })
  return <small className="slot-time">
    {format.formatRange(new Date(item.starts_at), new Date(item.ends_at))} {zone}
    {!!item.extra?.length && <span> · {item.extra.length + 1} meetings</span>}
  </small>
}

// Calendar arithmetic uses date keys so a week still spans seven local days across DST.
function dateKey(date: Date, zone: string) {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: zone }).format(date)
}

function shift(key: string, days: number) {
  const date = new Date(key + "T00:00:00Z")
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

function monday(key: string) {
  return shift(key, -((new Date(key).getUTCDay() + 6) % 7))
}

export function Timetable({ rounds }: { rounds: Event[] }) {
  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const local = browserZone === "Asia/Calcutta" ? "Asia/Kolkata" : browserZone
  const [zone, setZone] = useState(local)
  const [week, setWeek] = useState("")
  const events = rounds.flatMap(round => [round, ...(round.extra ?? []).map(date => ({ ...round, ...date }))])
    .flatMap(item => item.slot && item.starts_at && item.ends_at && item.phase !== "cancelled"
    ? [{ ...item, extra: null, start: new Date(item.starts_at), end: new Date(item.ends_at) }] : [])
    .sort((a, b) => a.start.getTime() - b.start.getTime())
  if (!events.length) return null
  const next = events.find(item => item.end.getTime() > Date.now()) ?? events[events.length - 1]
  const first = week || monday(dateKey(next.start, zone))
  const last = shift(first, 6)
  const shown = events.filter(item => dateKey(item.start, zone) <= last &&
    dateKey(new Date(item.end.getTime() - 1), zone) >= first)
  const label = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" })
  const day = new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: zone })
  const time = new Intl.DateTimeFormat(undefined, { timeStyle: "short", timeZone: zone })
  const slotLabel = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: zone })
  return <section id="timetable" tabIndex={-1} className="panel weekly-agenda" aria-label="My timetable">
    <div className="heading">
      <h2>My timetable</h2>
      <select aria-label="Timetable time zone" value={zone} onChange={e => setZone(e.target.value)}>
        {[...new Set([local, ...events.map(e => e.time_zone), "UTC"])].map(z => <option key={z}>{z}</option>)}
      </select>
    </div>
    <div className="week-nav">
      <button aria-label="Previous week" onClick={() => setWeek(shift(first, -7))}>←</button>
      <strong aria-live="polite">{label.formatRange(new Date(first), new Date(last))}</strong>
      <button aria-label="Next week" onClick={() => setWeek(shift(first, 7))}>→</button>
    </div>
    <div className="week-jumps">
      <button onClick={() => setWeek(monday(dateKey(new Date(), zone)))}>This week</button>
      <button onClick={() => setWeek("")}>Jump to next slot</button>
    </div>
    {shown.length === 0 && <p>No scheduled slots this week.</p>}
    {shown.map(item => {
      const date = dateKey(item.start, zone)
      const conflicts = shown.filter(other => other.id !== item.id && item.start < other.end && other.start < item.end)
      return <article key={item.id + item.starts_at}>
        <time className="agenda-date" dateTime={date}>
          {day.format(item.start)}<strong>{Number(date.slice(-2))}</strong>
        </time>
        <div><a href={"/rounds/" + item.id}>{item.title}</a>
          <p className="agenda-time">{time.formatRange(item.start, item.end)}</p>
          {item.slot !== slotLabel.format(item.start) &&
            <p>Slot · {item.slot}</p>}
          {item.venue && <p>{item.venue}</p>}
          {conflicts.length > 0 && <p className="overlap">Overlaps with {conflicts.map(c => c.title).join(", ")}</p>}
        </div>
      </article>
    })}
  </section>
}
