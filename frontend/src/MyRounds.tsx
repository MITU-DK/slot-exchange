import { LiveUpdates } from "./LiveUpdates"
import { CalendarExport } from "./CalendarExport"
import { SampleRound } from "./SampleRound"
import { Timetable, type Interval } from "./Timetable"
import { RoundContext, type RoundDetails } from "./RoundContext"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"
import "./dashboard.css"

const activityLabels = {
  cancelled: "Round cancelled",
  assigned: "Slot assigned",
  offered: "Swap offered",
  unmatched: "No swap available",
  confirmed: "Swap confirmed",
  declined: "Swap declined",
  expired: "Offer expired",
  invalidated: "Swap cancelled",
}

type Activity = {
  id: string
  kind: keyof typeof activityLabels
  occurred_at: string
  unread: boolean
}

type RoundSummary = RoundDetails & Interval & {
  organization_name?: string | null
  activity?: Activity[]
  id: string
  title: string
  organizing: boolean
  staff_role?: "owner" | "faculty" | "coordinator" | null
  slot: string | null
  choice_count: number
  waitlisted: boolean
  exchange: {
    original: string
    offered: string
    decision: "accept" | "decline" | null
    voted_at: string | null
    state: "pending" | "confirmed" | "declined" | "invalidated" | "expired"
  } | null
  phase: "open" | "closed" | "frozen" | "published" | "cancelled"
  request_cutoff: string
  proposal_expiry: string
  time_zone: string
}

const labels = {
  cancelled: "Round cancelled",
  open: "Collecting choices",
  closed: "Choices closed",
  frozen: "Plan under review",
  published: "Plan published",
}

function EventTime({ at, zone }: { at: string; zone: string }) {
  return <time dateTime={at}>{new Date(at).toLocaleString(undefined, {
    dateStyle: "medium", timeStyle: "short", timeZone: zone,
  })} ({zone})</time>
}

function Timeline({ round }: { round: RoundSummary }) {
  const entries = (round.activity ?? []).map(event => ({
    id: event.id, at: event.occurred_at, label: activityLabels[event.kind],
  }))
  if (!entries.length) return null
  if (round.exchange?.voted_at) entries.push({
    id: "vote", at: round.exchange.voted_at,
    label: round.exchange.decision === "accept" ? "You accepted" : "You declined",
  })
  entries.sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
  return <details className="timeline">
    <summary>Round activity</summary>
    <ol>{entries.map(entry => <li key={entry.id}>
      {entry.label}<EventTime at={entry.at} zone={round.time_zone} />
    </li>)}</ol>
  </details>
}

function Notice({ round, event, subject }: { round: RoundSummary; event: Activity; subject: string }) {
  const cache = useQueryClient()
  const read = useMutation({
    gcTime: 0,
    mutationFn: () => api("/rounds/activity/" + event.id + "/read", { method: "PUT" }),
    onSuccess: () => cache.invalidateQueries({ queryKey: ["my-rounds", subject] }),
  })
  const offer = event.kind === "offered"
  return <li>
    <div>
      <strong>{activityLabels[event.kind]} · {round.title}</strong>
      <p>{offer ? "Proposed slot · " + round.exchange?.offered : "Your slot · " + round.slot}</p>
      <p>{offer ? "Respond by " : ""}<EventTime at={offer ? round.proposal_expiry : event.occurred_at}
        zone={round.time_zone} /></p>
    </div>
    <div className="round-links">
      <a href={"/rounds/" + round.id}>Open round</a>
      <button disabled={read.isPending} onClick={() => read.mutate()}>Mark as read</button>
    </div>
    {read.error && <p role="alert">Couldn’t mark as read. Try again.</p>}
  </li>
}

function NextOffer({ round }: { round: RoundSummary }) {
  const offer = round.exchange
  if (!offer || offer.state !== "pending" || offer.decision) return null
  return <section className="next-offer" aria-labelledby="decision-title">
    <div>
      <p className="decision-label">Awaiting your response</p>
      <h2 id="decision-title">{round.title}</h2>
      <p>Respond by <EventTime at={round.proposal_expiry} zone={round.time_zone} /></p>
    </div>
    <div className="decision-slots">
      <div><small>Current slot</small><strong>{offer.original}</strong></div>
      <svg width="28" height="20" viewBox="0 0 28 20" fill="none" aria-hidden="true">
        <path d="M1 10h24m-8-8 8 8-8 8" stroke="currentColor" strokeWidth="2" />
      </svg>
      <div><small>Offered slot</small><strong>{offer.offered}</strong></div>
    </div>
    <a className="primary" href={"/rounds/" + round.id}>Review offer</a>
  </section>
}

function RoundEntry({ round, highlighted }: { round: RoundSummary; highlighted: boolean }) {
  const path = "/rounds/" + round.id
  const staffLabel = round.staff_role === "faculty" ? "Faculty" : round.staff_role === "coordinator" ? "Coordinator" : "Organizer"
  const exchange = round.exchange
  const deadline = round.phase === "open" ? round.request_cutoff : round.proposal_expiry
  return <li>
    <div>
      {round.organization_name && <p>{round.organization_name}</p>}
      <h3>{round.title}</h3>
      <RoundContext details={round} compact />
      <p>{round.slot ? <>Your slot · <strong>{round.slot}</strong></> : staffLabel} · {highlighted ? "Response needed" : labels[round.phase]}</p>
      {exchange && !highlighted && <div className="history-record">
        <strong>Exchange {exchange.state}</strong>
        <p>Original · {exchange.original} &nbsp; Offered · {exchange.offered}</p>
        <p>{exchange.decision === "accept" ? "You accepted" :
          exchange.decision === "decline" ? "You declined" : "No response recorded"}
          {exchange.voted_at && <time dateTime={exchange.voted_at}> · {new Date(exchange.voted_at).toLocaleString(undefined, {
            dateStyle: "medium", timeStyle: "short", timeZone: round.time_zone,
          })} ({round.time_zone})</time>}
        </p>
      </div>}
      {!highlighted && (round.phase === "open" || exchange?.state === "pending" || round.phase === "frozen") &&
        <p>{round.phase === "open" ? "Choose by" : round.phase === "frozen" ? "Offers expire" : "Response deadline"} <EventTime
          at={deadline} zone={round.time_zone} /></p>}
      <Timeline round={round} />
    </div>
    <div className="round-links">
      {round.slot && <a href={path}>View slot</a>}
      {round.organizing && <a href={path + "/manage"}>{round.staff_role && round.staff_role !== "owner" ? "View progress" : "Manage round"}</a>}
    </div>
  </li>
}

export const viewTitles = { rounds: "My rounds", requests: "Requests", offers: "Offers", history: "Exchange history" }
export type RoundView = keyof typeof viewTitles
type ExchangeView = Exclude<RoundView, "rounds">

export function exchangeView(value: string | null): ExchangeView | null {
  const key = value?.replace(/^\/account\//, "")
  return key === "requests" || key === "offers" || key === "history" ? key : null
}

function ExchangeEntry({ round, view }: { round: RoundSummary; view: ExchangeView }) {
  const offer = round.exchange
  const editable = round.phase === "open"
  const count = round.choice_count
  const action = view === "history" ? "View outcome" : view === "offers"
    ? offer?.decision ? "View offer" : "Review offer"
    : round.waitlisted ? "View waitlist" : !editable ? "View request" : count ? "Edit choices" : "Choose slots"
  return <li>
    <div>
      <h3>{round.title}</h3>
      <RoundContext details={round} compact />
      {view === "requests" ? <>
        <p>Current slot · <strong>{round.slot}</strong></p>
        <p>{round.waitlisted ? "On the waitlist" : count ? count + (count === 1 ? " choice saved" : " choices saved") : "No choices saved"}</p>
        {editable ? <p>Choose by <EventTime at={round.request_cutoff} zone={round.time_zone} /></p> :
          !round.waitlisted && <p>Choices closed. Waiting for publication.</p>}
      </> : view === "offers" && offer ? <>
        <p className="slot-change">{offer.original} <span aria-hidden="true">→</span> <strong>{offer.offered}</strong></p>
        <p>{offer.decision ? "Accepted · Waiting for other responses" : "Your response needed"}</p>
        <p>{offer.decision ? "Offer expires " : "Respond by "}<EventTime at={round.proposal_expiry} zone={round.time_zone} /></p>
      </> : <>
        <p>{round.phase === "cancelled" ? "Round cancelled" : offer ? "Exchange " + offer.state : "No swap available"}</p>
        <p>{offer?.state === "confirmed" ? <>Original slot · {offer.original} · </> : null}Current slot · <strong>{round.slot}</strong></p>
        <Timeline round={round} />
      </>}
    </div>
    <a className="exchange-action" href={"/rounds/" + round.id + "?from=" + view}>{action}</a>
  </li>
}

const empty = {
  requests: "No active requests. Check invitations for a new round.",
  offers: "No pending offers. New offers appear here when the organizer publishes a plan.",
  history: "No past exchanges yet. Completed rounds and unsuccessful requests will appear here.",
}

export function MyRounds({ subject, canCreate, view }: { subject: string; canCreate: boolean; view: RoundView | "invitations" }) {
  const [filter, setFilter] = useState<"All" | "Organizing" | "Participating" | "History">("All")
  const rounds = useQuery({
    queryKey: ["my-rounds", subject], gcTime: 0, retry: false, refetchInterval: 30000,
    queryFn: async ({ signal }): Promise<RoundSummary[]> => (await api("/rounds", { signal })).json(),
  })

  const all = rounds.data ?? []
  if (view === "invitations") {
    const open = all.filter(round => round.phase === "open" && round.slot !== null)
      .sort((a, b) => Date.parse(a.request_cutoff) - Date.parse(b.request_cutoff))
    return <section className="panel rounds">
      <div className="heading">
        <h2>Open invitations</h2>
        <button disabled={rounds.isFetching} onClick={() => rounds.refetch()}>Refresh</button>
      </div>
      <p>Rounds where you can still edit your choices, ordered by cutoff.</p>
      {rounds.isPending ? <p role="status">Checking invitations…</p> :
        rounds.error ? <p role="alert">{rounds.error.message}</p> :
        open.length ? <ul>{open.map(round => <li key={round.id}>
          <div>
            {round.organization_name && <p>{round.organization_name}</p>}
            <h3>{round.title}</h3>
            <RoundContext details={round} compact />
            <p>Your slot · {round.slot}</p>
            <p>Choose by <EventTime at={round.request_cutoff} zone={round.time_zone} /></p>
          </div>
          <a className="primary" href={"/rounds/" + round.id + "?from=invitations"}>View choices</a>
        </li>)}</ul> :
        <div className="first-round">
          <h3>No open invitations</h3>
          <p>Check My rounds for offers and past exchanges, or share your roster ID with your organizer.</p>
          <a href="/account/profile">Find my roster ID</a>
        </div>}
    </section>
  }
  const personal = all.filter(r => r.slot != null)
  const lists = {
    requests: personal.filter(r => r.waitlisted || ["open", "closed", "frozen"].includes(r.phase))
      .sort((a, b) => Number(b.phase === "open") - Number(a.phase === "open") || Date.parse(a.request_cutoff) - Date.parse(b.request_cutoff)),
    offers: personal.filter(r => r.exchange?.state === "pending")
      .sort((a, b) => Number(!!a.exchange?.decision) - Number(!!b.exchange?.decision) || Date.parse(a.proposal_expiry) - Date.parse(b.proposal_expiry)),
    history: personal.filter(r => r.phase === "cancelled" || (r.phase === "published" && !r.waitlisted && r.exchange?.state !== "pending")),
  }
  const navigation = <>
    <LiveUpdates view="inbox" id={subject} />
    <nav aria-label="Exchanges" className="exchange-nav">
      <a href="/account" aria-current={view === "rounds" ? "page" : undefined}>Overview</a>
      {(["requests", "offers", "history"] as const).map(key =>
        <a key={key} href={"/account/" + key} aria-current={view === key ? "page" : undefined}>
          {key === "history" ? "History" : viewTitles[key]}
          {rounds.isSuccess && <span>{lists[key].length}</span>}
        </a>)}
    </nav>
  </>
  if (view !== "rounds") return <>
    {navigation}
    <section className="panel rounds exchange-list">
      <div className="heading">
        <h2>{view === "requests" ? "Your choices" : view === "offers" ? "Pending exchanges" : "Past outcomes"}</h2>
        <button disabled={rounds.isFetching} onClick={() => rounds.refetch()}>Refresh</button>
      </div>
      {rounds.isPending ? <p role="status">Loading rounds…</p> :
        rounds.error ? <p role="alert">{rounds.error.message}</p> :
        lists[view].length ? <ul>{lists[view].map(round => <ExchangeEntry key={round.id} round={round} view={view} />)}</ul> :
        <div className="first-round"><p>{empty[view]}</p>
          <a href={view === "requests" ? "/invitations" : "/account"}>{view === "requests" ? "View invitations" : "View my rounds"}</a>
        </div>}
    </section>
  </>

  const nextOffer = lists.offers.find(round => !round.exchange?.decision)
  const hasSchedule = all.some(r => r.slot && r.starts_at && r.ends_at && r.phase !== "cancelled")
  const notices = all.flatMap(round =>
    (round.activity ?? []).filter(event => event.unread).map(event => ({ event, round }))
  ).sort((a, b) => Date.parse(b.event.occurred_at) - Date.parse(a.event.occurred_at))
  const groups = {
    All: all,
    Organizing: all.filter(round => round.organizing),
    Participating: all.filter(round => round.slot !== null),
    History: all.filter(round => round.phase === "cancelled" || (round.exchange && round.exchange.state !== "pending")),
  }
  const visible = groups[filter]

  return <>
    {navigation}
    {nextOffer && <NextOffer round={nextOffer} />}
    {(hasSchedule || notices.length > 0) && <div className="dashboard-jumps">
      {hasSchedule && <a href="#timetable">Timetable</a>}
      {notices.length > 0 && <a href="#notices-title">Unread updates · {notices.length}</a>}
    </div>}
    <div className="dashboard-layout">
      <section className="panel rounds round-index" aria-labelledby="round-list-title">
        <div className="heading">
          <h2 id="round-list-title">Round list</h2>
          <button disabled={rounds.isFetching} onClick={() => rounds.refetch()}>Refresh</button>
        </div>

        {(groups.Organizing.length > 0 || groups.History.length > 0) && <div className="round-filters" role="group" aria-label="Filter rounds">
          {(["All", "Organizing", "Participating", "History"] as const).map(group =>
            (group === "All" || groups[group].length > 0) &&
            <button key={group} aria-pressed={filter === group} onClick={() => setFilter(group)}>
              {group} ({groups[group].length})
            </button>)}
        </div>}
        {rounds.isPending ? <p role="status">Loading rounds…</p> :
          rounds.error ? <p role="alert">{rounds.error.message}</p> :
          visible.length ? <ul>{visible.map(round =>
            <RoundEntry key={round.id} round={round} highlighted={round === nextOffer} />)}</ul> :
            all.length ? <p>No rounds in this view. <button onClick={() => setFilter("All")}>Show all</button></p> :
            <div className="first-round">
              <h3>No rounds yet</h3>
              {canCreate ? <p>Create a round to assign slots and collect preferences.</p> : <p>Send your roster ID to the person organizing your mock interview.
                New assignments appear here automatically.</p>}
              <a href="/demo">Practice with a sample round →</a>
            </div>}
      </section>
      <div className="dashboard-side">
        {rounds.isSuccess && <SampleRound />}
        {rounds.isSuccess && <Timetable rounds={all} />}
        {rounds.isSuccess && <CalendarExport />}
        {notices.length > 0 && <section className="panel notices" aria-labelledby="notices-title">
          <h2 tabIndex={-1} id="notices-title" aria-live="polite">Unread updates ({notices.length})</h2>
          <ul>{notices.map(({ event, round }) =>
            <Notice key={event.id} event={event} round={round} subject={subject} />)}</ul>
        </section>}
        {rounds.isSuccess && !all.length && <RosterId subject={subject} />}
      </div>
    </div>

  </>
}

export function RosterId({ subject }: { subject: string }) {
  const [message, setMessage] = useState("")
  async function copyId() {
    try {
      await window.navigator.clipboard.writeText(subject)
      setMessage("Roster ID copied.")
    } catch {
      setMessage("Select the ID above and copy it manually.")
    }
  }

  return <section className="panel roster-id">
      <h2>Your roster ID</h2>
      <p>Share this ID privately with your organizer so they can match your account to your slot.</p>
      <div className="heading"><code>{subject}</code><button onClick={copyId}>Copy ID</button></div>
      <div role="status">{message}</div>
    </section>
}
