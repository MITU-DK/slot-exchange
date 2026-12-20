import { Market } from "./Market"
import { SlotTime, type Interval } from "./Timetable"
import { objectiveHelp, RoundContext, type RoundDetails } from "./RoundContext"
import { useLayoutEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api, ApiError } from "./api"
import { LiveUpdates } from "./LiveUpdates"
import "./participant.css"

export type Decision = "accept" | "decline"
export type Offer = {
  replacement?: boolean
  proposal_id: string
  offered_slot: string
  expires_at: string
  state: "pending" | "declined" | "expired" | "confirmed" | "invalidated"
  decision: Decision | null
  remaining: number
}

type Round = RoundDetails & {
  can_wait?: boolean
  waiting?: boolean
  queue_position?: number | null
  team?: string
  team_size?: number
  times?: Record<string, Interval>
  conflicts?: string[]
  sessions?: Record<string, string>
  title: string
  cancelled: boolean
  published: boolean
  unmatched_reason?: "no_choices" | "conflict" | "overlap" | "no_cycle" | "unproved" | null
  offer: Offer | null
  slot: string
  accepts: string[]
  pair_only?: boolean
  ranks?: Record<string, number>
  available: string[]
  request_cutoff: string
  time_zone: string
  editable: boolean
}

function deadline(value: string, zone: string) {
  return <time dateTime={value}>{new Date(value).toLocaleString(undefined, {
    timeZone: zone, dateStyle: "medium", timeStyle: "short",
  })} ({zone})</time>
}

function timeChange(current?: Interval, target?: Interval) {
  if (!current?.starts_at || !target?.starts_at || current.extra?.length || target.extra?.length) return null
  const delta = (Date.parse(target.starts_at) - Date.parse(current.starts_at)) / 60000
  const minutes = Math.abs(delta)
  if (!Number.isInteger(delta) || !minutes || minutes >= 1440) return null
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  const parts = []
  if (hours) parts.push(hours + (hours === 1 ? " hour" : " hours"))
  if (rest) parts.push(rest + (rest === 1 ? " minute" : " minutes"))
  return "Starts " + parts.join(" ") + (delta > 0 ? " later" : " earlier")
}

export function Assignment({ title, slot, proposed, times, zone }: {
  title?: string; slot: string; proposed?: string; times?: Round["times"]; zone?: string
}) {
  const current = times?.[slot]
  const target = proposed ? times?.[proposed] : undefined
  const difference = timeChange(current, target)
  return <div className="assignment">
    {title && <h2>{title}</h2>}
    <div className="transfer">
      <div>
        <strong>Your current slot · {slot}</strong>
        <SlotTime item={current} zone={zone} />
      </div>
      {proposed && <>
        <span aria-hidden="true">→</span>
        <div>
          <strong>Proposed slot · {proposed}</strong>
          <SlotTime item={target} zone={zone} />
        </div>
      </>}
    </div>
    {difference && <p className="time-shift">{difference}</p>}
  </div>
}

type Selection = Pick<Round, "objective" | "available" | "accepts" | "editable" | "times" | "conflicts" | "sessions" | "ranks" | "pair_only" | "team"> & { time_zone?: string }

export function Choices({ round, submit, busy, draft, setDraft, demo = false, failure }: {
  failure?: string
  draft: string[] | null; setDraft: (choices: string[] | null) => void
  round: Selection; submit: (slots: string[], ranks?: Record<string, number>, direct?: boolean) => void; busy: boolean; demo?: boolean
}) {
  const [pairOnly, setPairOnly] = useState<boolean | null>(null)
  const direct = draft && pairOnly !== null ? pairOnly : !!round.pair_only
  const [ranking, setRanking] = useState<boolean | null>(null)
  const groups = new Map<string, string[]>()
  for (const slot of round.available) {
    const label = round.sessions && Object.hasOwn(round.sessions, slot) ? round.sessions[slot] : slot
    const seats = groups.get(label) ?? []
    seats.push(slot)
    groups.set(label, seats)
  }
  const options = [...groups].map(([label, seats]) => ({ label, seats, slot: seats[0] }))
  // Only the display order changes. Rank order still follows the student's choices.
  const start = (slot: string) => {
    const at = round.times?.[slot]?.starts_at
    return at ? Date.parse(at) : Infinity
  }
  options.sort((a, b) => start(a.slot) - start(b.slot))
  const shared = Object.keys(round.sessions ?? {}).length > 0
  const blocked = new Set(round.conflicts)
  const available = options.flatMap(option => option.seats).filter(slot => !blocked.has(slot))
  const choices = (round.editable && draft ? draft : round.accepts).filter(slot => !blocked.has(slot))
  const chosen = options.filter(o => choices.includes(o.slot))
    .sort((a, b) => choices.indexOf(a.slot) - choices.indexOf(b.slot))
  const allowRanking = round.objective !== "participation"
  const savedRanks = allowRanking && Object.keys(round.ranks ?? {}).length > 0
  const ranked = chosen.length > 1 && (draft && ranking !== null ? ranking : savedRanks)
  const ranks = ranked ? Object.fromEntries(chosen.flatMap((option, i) =>
    option.seats.map(seat => [seat, i + 1]))) : undefined
  const changed = direct !== !!round.pair_only || choices.length !== round.accepts.length || choices.some(s => !round.accepts.includes(s)) ||
    (ranked !== savedRanks) || (ranked && choices.some(s => round.ranks?.[s] !== ranks?.[s]))
  const summary = useRef<HTMLSpanElement>(null)
  const rankList = useRef<HTMLOListElement>(null)
  const moved = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (moved.current !== null) {
      rankList.current?.children.item(moved.current)?.querySelector("span")?.focus()
      moved.current = null
    }
  }, [draft])
  function move(index: number, offset: number) {
    const ordered = [...chosen]
    const [item] = ordered.splice(index, 1)
    moved.current = index + offset
    ordered.splice(index + offset, 0, item)
    setDraft(ordered.flatMap(option => option.seats))
  }
  if (!round.editable) return <section className="locked">
    <h2>Preference changes are closed.</h2>
    {round.pair_only && <p>Direct swaps only</p>}
    <p>{round.accepts.length ? "Your saved choices" : "You kept your current slot."}</p>
    <ul>{options.filter(o => round.accepts.includes(o.slot)).map(o => <li key={o.slot}>
      {round.ranks?.[o.slot] ? "Rank " + round.ranks[o.slot] + " · " : ""}{o.label}
    </li>)}</ul>
    {draft && <Feedback error focus={!!failure}>Your unsaved edits were excluded.</Feedback>}
    {round.accepts.length > 0 && <p>Waiting for the organizer to publish offers.</p>}
  </section>
  return <fieldset disabled={busy} className="choices">
    <legend>{shared ? "Which sessions would you accept?" : "Which slots would you accept?"}</legend>
    {shared && <p>Choose a session to accept any one of its seats.</p>}
    <p>Choose every time you can attend. {ranked ? "Rank 1 is your first choice." : "All choices count equally."}</p>
    {available.length === 0 && <p role="status">No other times are available. You keep your current slot.</p>}
    {options.length > 3 && <div className="bulk-choices">
      <button type="button" aria-disabled={choices.length === available.length}
        onClick={() => { if (choices.length !== available.length) setDraft(available) }}>Select all</button>
      <button type="button" aria-disabled={!choices.length}
        onClick={() => { if (choices.length) setDraft([]) }}>Clear selection</button>
    </div>}
    {round.accepts.some(slot => blocked.has(slot)) &&
      <p role="status">Some saved choices now overlap other assignments. They’ll be skipped while they conflict.</p>}
    {options.length > 8 && <a className="skip-choices" href="#choice-summary">Skip to selection and save</a>}
    <div className="slot-grid">
      {options.map(({ slot, label, seats }) => <label key={slot}>
        <input type="checkbox" disabled={blocked.has(slot)} checked={choices.includes(slot)} onChange={event => {
          setDraft(event.target.checked ? [...choices, ...seats] : choices.filter(s => !seats.includes(s)))
        }} /><span>{label}
          {shared && <small className="slot-time">{seats.length} assigned {seats.length === 1 ? "seat" : "seats"}</small>}
          <SlotTime item={round.times?.[slot]} zone={round.time_zone} />
          {blocked.has(slot) && <small className="slot-time">Overlaps another assignment</small>}
        </span>
      </label>)}
    </div>
    {!demo && !!choices.length && <div className="ranking">
      <button type="button" aria-pressed={direct} onClick={() => { setPairOnly(!direct); setDraft(choices) }}>
        Direct swaps only · {direct ? "On" : "Off"}
      </button>
      <p>{round.team ? (direct ? "Only two teams can exchange." : "Two or three teams can exchange.") : direct ? "Only two-person swaps are eligible." : "Two-person and three-person exchanges are eligible."}</p>
    </div>}
    {!allowRanking && <p>Rankings are off for this round.</p>}
    {!demo && allowRanking && chosen.length > 1 && <section className="ranking">
      <button type="button" onClick={() => { setRanking(!ranked); setDraft(choices) }}>
        {ranked ? "Give all choices equal priority" : "Rank choices"}
      </button>
      {ranked && <>
        <p>We maximize the number of students helped first. {objectiveHelp[round.objective ?? "satisfaction"]}</p>
        {chosen.length > 8 && <a className="skip-choices" href="#choice-summary">Skip ranking and review selection</a>}
        <ol ref={rankList}>{chosen.map((option, i) => <li key={option.slot}>
          <span tabIndex={-1}>{i + 1}. {option.label}</span>
          <button aria-label={"Move " + option.label + " up"} disabled={!i} onClick={() => move(i, -1)}>↑</button>
          <button aria-label={"Move " + option.label + " down"} disabled={i === chosen.length - 1}
            onClick={() => move(i, 1)}>↓</button>
        </li>)}</ol>
      </>}
    </section>}
    <div className="selection-count">
      <span ref={summary} id="choice-summary" tabIndex={-1} aria-live="polite">{chosen.length} selected{changed && !demo ? " · Unsaved changes" : ""}</span>
      {changed && <button type="button" onClick={() => {
        setRanking(null)
        setPairOnly(null)
        setDraft(null)
        summary.current?.focus()
      }}>Undo changes</button>}
    </div>
    {!demo && changed && !choices.length && <p>Choose Opt out to remove your saved choices.</p>}
    {failure && <Feedback error>{failure}</Feedback>}
    <div className="choice-actions">
      <button className="primary" disabled={!choices.length || (!demo && !changed)}
        onClick={() => submit(choices, ranks, direct)}>{demo ? "Find my swap" : "Save choices"}</button>
      <button onClick={() => submit([])}>{demo ? "Keep my slot" : "Opt out"}</button>
    </div>
    {!demo && <p>Opting out clears all saved choices for this round.</p>}
  </fieldset>
}

function Feedback({ children, error = false, focus = true }: {
  children: React.ReactNode; error?: boolean; focus?: boolean
}) {
  // A disabled submit button drops focus. Use either focus or a live announcement,
  // so someone who moved on is not interrupted by a second reading.
  const [restore] = useState(() => focus && document.activeElement === document.body)
  const message = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    if (restore && document.activeElement === document.body) message.current?.focus()
  }, [restore])
  if (!restore) return <p className="decision-feedback" data-error={error} role={error ? "alert" : "status"}>{children}</p>
  return <h2 className="decision-feedback" data-error={error} ref={message} tabIndex={-1}>{children}</h2>
}

function Preferences({ round, id, subject }: { round: Round; id: string; subject: string }) {
  const cache = useQueryClient()
  const [draft, setDraft] = useState<string[] | null>(null)
  const key = ["round", id, subject]
  const save = useMutation({
    gcTime: 0, retry: false,
    mutationFn: (input: { accepts: string[]; pair_only?: boolean; ranks?: Record<string, number> }) => api("/rounds/" + id + "/me/preferences", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
    onSuccess: async (_, { accepts, ranks, pair_only }) => {
      await cache.cancelQueries({ queryKey: key })
      void cache.invalidateQueries({ queryKey: ["market", id] })
      setDraft(null)
      cache.setQueryData<Round>(key, current => current && { ...current, accepts, ranks, pair_only })
    },
    onError: error => {
      if (error instanceof ApiError && error.status === 409) void cache.invalidateQueries({ queryKey: key })
    },
  })
  return <>
    <p className="round-deadline"><strong>Request cutoff</strong> {deadline(round.request_cutoff, round.time_zone)}</p>
    <Choices key={JSON.stringify([round.ranks, round.pair_only])} draft={draft} setDraft={value => { save.reset(); setDraft(value) }}
      failure={save.error?.message} round={round} submit={(accepts, ranks, direct) => save.mutate({ accepts, ranks, pair_only: direct || undefined })} busy={save.isPending} />
    {save.isPending && <p role="status">Saving…</p>}
    {save.isSuccess && <Feedback>{save.variables.accepts.length ? "Choices saved." : "You opted out."}</Feedback>}
    {!round.team && round.editable && round.accepts.length > 0 && <Market id={id} />}
  </>
}

export function ResponseActions({ respond, busy, restore }: {
  respond: (decision: Decision) => void; busy: boolean; restore?: Decision | null
}) {
  return <fieldset disabled={busy} className="response-actions">
    <legend>Do you want to swap?</legend>
    <p>Your slot changes only if everyone accepts. Declining cancels this exchange for the whole group.</p>
    <div className="choice-actions">
      <button className="primary" autoFocus={restore === "accept"} onClick={() => respond("accept")}>Accept exchange</button>
      <button autoFocus={restore === "decline"} onClick={() => respond("decline")}>Decline exchange</button>
    </div>
  </fieldset>
}

function VotePanel({ offer, roundId, zone, slot }: { offer: Offer; roundId: string; zone: string; slot: string }) {
  const [choice, setChoice] = useState<Decision | null>(null)
  const review = useRef<HTMLHeadingElement>(null)
  const [previous, setPrevious] = useState<Decision | null>(null)
  useLayoutEffect(() => {
    if (choice) review.current?.focus()
  }, [choice])
  const cache = useQueryClient()
  const refresh = () => cache.invalidateQueries({ queryKey: ["round", roundId] })
  const vote = useMutation({
    gcTime: 0, retry: false,
    mutationFn: (decision: Decision) => api("/proposals/" + offer.proposal_id + "/votes", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision }),
    }),
    onSettled: refresh,
  })
  if (offer.state === "confirmed") return <Feedback focus={!vote.isIdle}>Exchange confirmed. Your new slot is shown above.</Feedback>
  if (offer.state === "invalidated") return <Feedback focus={!vote.isIdle}>An exchange condition changed. This exchange was cancelled.</Feedback>
  if (offer.state === "declined") return <Feedback focus={!vote.isIdle}>Exchange declined. You keep your slot.</Feedback>
  if (offer.state === "expired") return <Feedback focus={!vote.isIdle}>Offer expired. You keep your slot.</Feedback>
  return <>
    {offer.replacement && <p>A previous offer was declined. Review this new exchange. Earlier votes don’t count.</p>}
    <p className="round-deadline"><strong>Response deadline</strong> {deadline(offer.expires_at, zone)}</p>
    {offer.decision === "accept" ?
      <Feedback focus={!vote.isIdle}>You accepted. {offer.remaining
        ? `Waiting for ${offer.remaining} more response${offer.remaining === 1 ? "" : "s"}.`
        : "Everyone accepted. The slot change is awaiting confirmation."}</Feedback> :
      vote.isSuccess ? <Feedback>Response sent. Refresh status to check the result.</Feedback> :
      choice ? <section className="vote-review" aria-label="Review response">
        <h2 ref={review} tabIndex={-1} aria-describedby="vote-final vote-effect">{choice === "accept" ? "Confirm acceptance?" : "Decline this exchange?"}</h2>
        <p id="vote-final">Your response is final.</p>
        <p id="vote-effect">{choice === "accept"
          ? <>You keep <strong>{slot}</strong> until everyone accepts. Then your slot changes to <strong>{offer.offered_slot}</strong>.</>
          : <>You keep <strong>{slot}</strong>. This cancels the exchange for everyone in the group.</>}</p>
        {vote.error && <Feedback error>{vote.error.message}</Feedback>}
        <div className="choice-actions">
          <button disabled={vote.isPending} onClick={() => { setPrevious(choice); setChoice(null); vote.reset() }}>Cancel</button>
          <button className={choice === "accept" ? "primary" : "decline"} disabled={vote.isPending}
            aria-describedby="vote-final vote-effect"
            onClick={() => vote.mutate(choice)}>{choice === "accept" ? "Confirm acceptance" : "Confirm decline"}</button>
        </div>
      </section> : <ResponseActions busy={vote.isPending} respond={setChoice} restore={previous} />}
    {vote.isPending && <p role="status">Saving response…</p>}
    <button disabled={vote.isPending} onClick={() => refresh()}>Refresh status</button>
  </>
}

function Unmatched({ round }: { round: Round }) {
  const explanations = {
    unproved: "The search stopped before checking every possible plan. The published plan has no offer for you.",
    no_choices: "You had no alternatives saved when requests closed.",
    conflict: "All your saved alternatives overlapped your schedule when the organizer ran matching.",
    overlap: "A swap was possible, but it needed a slot used in another exchange in the published plan.",
    no_cycle: round.team
      ? "No exchange worked for your whole team and another team of the same size."
      : round.pair_only
        ? "None of your choices worked for a direct two-person swap."
        : "None of your choices formed a two-way or three-way swap that worked for everyone.",
  }
  const reason = round.unmatched_reason
  return <section className="unmatched" aria-labelledby="unmatched-title">
    <h2 id="unmatched-title">Your slot stays the same</h2>
    <p role="status">{reason ? explanations[reason] : "This round has no offer for you. The original matching reason is unavailable."}</p>
    {!round.can_wait && <p>{reason === "no_choices"
      ? "To request a swap next time, save at least one alternative before the cutoff."
      : <>Plan to attend your current slot. If you can’t make it, contact the organizer. <a href="/account">View my timetable</a></>}</p>}
  </section>
}

function Waitlist({ id, waiting, position }: { id: string; waiting: boolean; position?: number | null }) {
  const cache = useQueryClient()
  const change = useMutation({
    retry: false,
    mutationFn: () => api("/rounds/" + id + "/me/waitlist", { method: waiting ? "DELETE" : "PUT" }),
    onSettled: () => cache.invalidateQueries({ queryKey: ["round", id] }),
  })
  return <section aria-label="Exchange waitlist">
    <h2>{waiting ? "You’re on the waitlist" : "Still interested in swapping?"}</h2>
    {waiting && position && <p role="status">Queue position {position}. Only compatible requests qualify.</p>}
    <p>If someone declines, the first person in line whose choices fit gets a new offer.
      Everyone votes again. Leaving and rejoining puts you at the end of the line.</p>
    <button disabled={change.isPending} onClick={() => change.mutate()}>
      {waiting ? "Leave waitlist" : "Join waitlist"}
    </button>
    {change.error && <p role="alert">{change.error.message}</p>}
  </section>
}

export function MyRound({ id, subject }: { id: string; subject: string }) {
  const query = useQuery({
    queryKey: ["round", id, subject], retry: false, gcTime: 0,
    queryFn: async ({ signal }): Promise<Round> => (await api("/rounds/" + id + "/me", { signal })).json(),
  })
  if (query.isPending) return <p role="status">Loading your slot…</p>
  const denied = query.error instanceof ApiError && [401, 403].includes(query.error.status)
  if (!query.data || denied) return <section className="panel">
    <h1>Your round</h1>
    <p role="alert">{query.error?.message}</p>
    {denied && <p>Use the account you shared with the organizer. Check your roster ID in <a href="/account">your account</a>.</p>}
    <button onClick={() => query.refetch()}>Retry</button>
  </section>
  const round = query.data
  return <section className="panel participant student-round">
    <LiveUpdates id={id} view="me" />
    <h1>{round.title || "Your round"}</h1>
    <RoundContext details={round} />
    {round.team && <p>Team {round.team} · {round.team_size} members. You move together only if everyone accepts.</p>}
    <Assignment slot={round.slot} times={round.times} zone={round.time_zone}
      proposed={round.offer?.state === "pending" ? round.offer.offered_slot : undefined} />
    {round.times && Object.values(round.times).some(time => time.extra?.length) &&
      <details className="lab-dates">
        <summary>All lab dates</summary>
        {Object.entries(round.times).filter(([slot]) => slot === round.slot || round.available.includes(slot))
          .map(([slot, time]) => <div key={slot}>
            <strong>{slot}</strong>
            {[time, ...time.extra ?? []].map(date => <SlotTime key={date.starts_at}
              item={{ ...date, extra: null }} zone={round.time_zone} />)}
          </div>)}
      </details>}
    {query.error && <p role="alert">Showing the last known status. <button onClick={() => query.refetch()}>Retry</button></p>}
    {round.cancelled ? <p role="status">The organizer cancelled this round. You keep your original slot.</p> :
      !round.published ? <Preferences round={round} id={id} subject={subject} /> :
      round.offer ? <VotePanel key={round.offer.proposal_id} slot={round.slot} offer={round.offer} roundId={id} zone={round.time_zone} /> :
      <Unmatched round={round} />}
    {round.can_wait && <Waitlist id={id} waiting={!!round.waiting} position={round.queue_position} />}
    {round.waiting && !round.can_wait && <p>The waitlist closed without a new offer.</p>}
  </section>
}
