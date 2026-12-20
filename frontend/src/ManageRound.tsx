import { ExchangeExplorer } from "./ExchangeExplorer"
import { Simulation } from "./Simulation"
import { ExchangeMonitor } from "./ExchangeMonitor"
import { useLayoutEffect, useRef, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { api } from "./api"
import { LiveUpdates } from "./LiveUpdates"
import { RoundHeader, RoundRoster, type Progress } from "./Roster"
import "./review.css"

type FrozenPlan = {
  version: number
  published: boolean
  upper_bound?: number
  stop?: string
  greedy_count: number
  greedy_slot_cycles: string[][] | null
  slot_cycles: string[][]
}

function Coverage({ label, count, total }: { label: string; count: number; total: number }) {
  return <div className="coverage">
    <span>{label}</span>
    <div aria-hidden="true"><div style={{ width: (100 * count / total) + "%" }} /></div>
    <b>{count} of {total}</b>
  </div>
}

function Exchanges({ groups }: { groups: string[][] }) {
  return <ol className="exchange-list">
    {groups.map((slots, i) => <li key={slots[0]}>
      <details>
        <summary>
          <span>{i + 1} · {slots.length > 3 ? "Team exchange" : slots.length === 2 ? "Pair" : "Three-way"}</span>
          <b>{[...slots, slots[0]].join(" → ")}</b>
        </summary>
        <ul>{slots.map((slot, index) => <li key={slot}>
          The holder of <b>{slot}</b> gets <b>{slots[(index + 1) % slots.length]}</b>.
        </li>)}</ul>
      </details>
    </li>)}
  </ol>
}

function destinations(groups: string[][]) {
  const moves = new Map<string, string>()
  for (const slots of groups) {
    slots.forEach((slot, i) => moves.set(slot, slots[(i + 1) % slots.length]))
  }
  return moves
}

function PlanChanges({ baseline, selected }: { baseline: string[][]; selected: string[][] }) {
  const first = destinations(baseline)
  const best = destinations(selected)
  const changed = [...new Set([...first.keys(), ...best.keys()])]
    .filter(slot => first.get(slot) !== best.get(slot))
  if (!changed.length) return null
  return <details className="plan-changes">
    <summary>Compare offers by original slot ({changed.length} different)</summary>
    <table>
      <caption>Only slots with different offers are shown.</caption>
      <thead><tr><th scope="col">Original</th><th scope="col">Pairs first</th><th scope="col">Selected</th></tr></thead>
      <tbody>{changed.map(slot => <tr key={slot}>
        <th scope="row">{slot}</th>
        <td>{first.get(slot) ?? "No offer"}</td>
        <td>{best.get(slot) ?? "No offer"}</td>
      </tr>)}</tbody>
    </table>
  </details>
}

function Review({ plan, total, published, canReview }: { plan: FrozenPlan; total: number; published: boolean; canReview: boolean }) {
  const count = plan.slot_cycles.flat().length
  const gain = count - plan.greedy_count
  const proved = !plan.stop || plan.stop === "proved"
  const gap = (plan.upper_bound ?? count) - count
  return <>
    <div className="comparison">
      <h3>People offered a swap</h3>
      <Coverage label="Pairs first" count={plan.greedy_count} total={total} />
      <Coverage label={proved ? "Optimal" : "Selected"} count={count} total={total} />
      <p id="plan-proof">{proved ? "This plan is optimal for the frozen choices." : gap > 0
        ? `Search stopped early. At most ${gap} more ${gap === 1 ? "person could" : "people could"} receive an offer.`
        : "Maximum coverage proved. A better ranking or market tie-break may still exist."}</p>
      <p>{gain ? `The ${proved ? "optimal" : "selected"} plan reaches ${gain} more ${gain === 1 ? "person" : "people"}.` :
        count ? "Both plans reach the same number of people." : proved ? "No exchanges are possible." : "No exchanges found within the search budget."}</p>
    </div>
    {canReview && plan.slot_cycles.length > 5 &&
      <a className="skip-exchanges" href="#plan-actions">Skip to publication controls</a>}
    <ExchangeExplorer selected={plan.slot_cycles} baseline={plan.greedy_slot_cycles} />
    {plan.greedy_slot_cycles && <PlanChanges baseline={plan.greedy_slot_cycles} selected={plan.slot_cycles} />}
    <h3>{published ? "Published exchanges" : proved ? "Optimal exchanges" : "Selected exchanges"}</h3>
    {count > 0 && <>
      <p>Each person takes the next slot in the loop. Expand a group to see each move.</p>
      <Exchanges groups={plan.slot_cycles} />
    </>}
    {total > count && <p>{total - count} {total - count === 1 ? "person keeps" : "people keep"} their original slot without an offer.</p>}
    {plan.greedy_slot_cycles == null ?
      <p>Only the pairs-first count was saved for this version.</p> :
      plan.greedy_slot_cycles.length > 0 && <details className="baseline">
        <summary>Compare pairs-first exchanges</summary>
        <p>This alternative is for comparison only.</p>
        <Exchanges groups={plan.greedy_slot_cycles} />
      </details>}
  </>
}

function PreviewQueue({ path, data, refresh }: { path: string; data: Progress; refresh: () => Promise<unknown> }) {
  const job = data.preview_job
  const queued = job?.state === "queued"
  const update = useMutation({
    gcTime: 0, retry: false,
    mutationFn: () => api(path + "/preview-job", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: data.snapshot_version, enabled: !queued, generation: job?.generation ?? 0 }),
    }),
    onSettled: refresh,
  })
  return <div className="preview-queue">
    <p>{queued ? job.attempts ? "Preparing the preview failed. An automatic retry is scheduled."
      : "Preview scheduled for the request cutoff. You still decide when to publish."
      : job?.state === "dead" ? "Automatic preparation stopped. Retry or freeze the plan manually."
      : "The organizer can review matches after cutoff before any offers go out."}</p>
    <button disabled={update.isPending} onClick={() => update.mutate()}>
      {queued ? "Cancel scheduled preview" : job?.state === "dead" ? "Retry preview" : "Schedule preview at cutoff"}
    </button>
    {update.error && <p role="alert">{update.error.message}</p>}
  </div>
}

export function ManageRound({ id }: { id: string }) {
  const path = "/rounds/" + id
  const [plan, setPlan] = useState<FrozenPlan>()
  const [confirming, setConfirming] = useState(false)
  const publishButton = useRef<HTMLButtonElement>(null)
  const cancelButton = useRef<HTMLButtonElement>(null)
  const reviewTitle = useRef<HTMLHeadingElement>(null)
  const returnToCancel = useRef(false)
  const [cancelling, setCancelling] = useState(false)
  useLayoutEffect(() => {
    if (!cancelling && returnToCancel.current) {
      cancelButton.current?.focus()
      returnToCancel.current = false
    }
  }, [cancelling])
  useLayoutEffect(() => {
    if (plan) reviewTitle.current?.focus()
  }, [plan])
  const returnToPublish = useRef(false)
  useLayoutEffect(() => {
    if (!confirming && returnToPublish.current) {
      publishButton.current?.focus()
      returnToPublish.current = false
    }
  }, [confirming])
  const status = useQuery({
    queryKey: ["status", id], retry: false, gcTime: 0,
    queryFn: async ({ signal }): Promise<Progress> =>
      (await api(path + "/status", { signal })).json(),
  })
  const cancellation = useMutation({
    mutationFn: () => api(path + "/cancel", { method: "POST" }),
    retry: false, gcTime: 0,
    onSettled: async () => { await status.refetch() },
  })
  const cancelledTitle = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    if (cancellation.isSuccess) cancelledTitle.current?.focus()
  }, [cancellation.isSuccess])
  const action = useMutation({
    gcTime: 0, retry: false,
    mutationFn: async (current?: FrozenPlan): Promise<FrozenPlan> => {
      if (!current) return (await api(path + "/plan", { method: "POST" })).json()
      await api(path + "/publish", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: current.version }),
      })
      return { ...current, published: true }
    },
    onSuccess: updated => {
      setConfirming(false)
      setPlan(updated)
      if (updated.published) void status.refetch()
    },
    onError: () => {
      setConfirming(false)
      void status.refetch()
    },
  })
  const approval = useMutation({
    mutationFn: (version: number) => api(path + "/approve", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version }),
    }),
    retry: false, gcTime: 0, onSettled: () => status.refetch(),
  })
  if (status.isPending) return <p role="status">Checking round…</p>
  if (status.error) return <p role="alert">{status.error.message} <button onClick={() => status.refetch()}>Retry</button></p>
  const data = status.data
  if (data.staff_role && data.staff_role !== "owner") return <>
    <LiveUpdates id={id} view="status" />
    <RoundHeader data={data} frozen={data.phase !== "open"} />
    <div className="round-layout">
      <div className="round-work">
        <section className="panel review">
          <h2>{data.staff_role === "faculty" ? "Faculty" : "Coordinator"} view</h2>
          {data.review_slots && <>
            <h3>Frozen plan · Version {data.snapshot_version}</h3>
            {data.review_slots.length ? <Exchanges groups={data.review_slots} /> : <p>No exchanges proposed.</p>}
            {data.approved ? <p>Faculty approval recorded.</p> :
              <button disabled={approval.isPending || data.publication_window !== "ready"}
                onClick={() => approval.mutate(data.snapshot_version!)}>Approve frozen plan</button>}
            {approval.error && <p role="alert">{approval.error.message}</p>}
          </>}
          <p>{data.phase === "cancelled" ? "Round cancelled." :
            data.participating + " of " + data.assignments.length + " selected alternatives."}</p>
          <a href="/account">Return to my rounds</a>
        </section>
        {data.phase === "published" &&
          <ExchangeMonitor id={id} data={data} fetching={status.isFetching} refresh={() => status.refetch()} />}
      </div>
      <RoundRoster id={id} data={data} />
    </div>
  </>
  if (data.phase === "cancelled" || cancellation.isSuccess) return <>
    <div className="round-header"><h1>{data.title}</h1></div>
    <div className="round-layout">
      <section className="panel review">
        <h2 ref={cancelledTitle} tabIndex={-1}>Round cancelled</h2>
        <p role="status">Everyone keeps their original slot. No offers were issued.</p>
        <a href="/account">Return to my rounds</a>
      </section>
      <RoundRoster id={id} data={data} />
    </div>
  </>
  const published = plan?.published || data.phase === "published"
  const ready = data.publication_window === "ready"
  const count = plan?.slot_cycles.flat().length ?? 0
  const load = () => action.mutate(undefined)
  return <>
    <LiveUpdates id={id} view="status" />
    <RoundHeader data={data} frozen={!!plan || data.phase !== "open"} />
    <div className="round-layout">
      <div className="round-work">
        {data.phase === "published" &&
          <ExchangeMonitor id={id} data={data} fetching={status.isFetching} refresh={() => status.refetch()} />}
        {cancelling && !published ? <section className="panel review" aria-labelledby="cancel-title">
          <h2 id="cancel-title">Cancel this round?</h2>
          <p id="cancel-note">All {data.assignments.length} participants will be notified. Everyone keeps their original slot.
            This stops matching and cannot be undone.</p>
          <div className="heading">
            <button autoFocus aria-describedby="cancel-note" disabled={cancellation.isPending} onClick={() => {
              returnToCancel.current = true
              setCancelling(false)
              cancellation.reset()
            }}>
              Keep round
            </button>
            <button className="cancel-round" disabled={cancellation.isPending} onClick={() => cancellation.mutate()}>
              {cancellation.isPending ? "Cancelling…" : "Confirm cancellation"}
            </button>
          </div>
        </section> : <section className="panel review">
          <div className="heading">
            <h2 ref={reviewTitle} tabIndex={-1} aria-describedby={plan ? "plan-version plan-proof" : undefined}>
              {published ? "Published plan" : data.publication_window === "collecting" ? "Collecting choices" : "Review matches"}
            </h2>
            {published && !plan && <button disabled={action.isPending} onClick={load}>View published plan</button>}
            {plan && <span id="plan-version">Version {plan.version} · {published ? "Published" : "Frozen"}</span>}
          </div>
          {!published && !plan && <div className="participation">
            <strong>{data.participating} of {data.assignments.length}</strong> people selected alternatives
            <progress aria-label="People who selected alternatives" value={data.participating} max={data.assignments.length} />
            {data.projected_people != null && <p role="status">
              {data.projected_people} of {data.assignments.length} could swap with the current choices.
              {data.projected_upper_bound != null && (data.projected_upper_bound === data.projected_people
                ? " This is the maximum coverage."
                : ` The upper bound is ${data.projected_upper_bound} people.`)}
            </p>}
          </div>}
          {data.phase === "open" && !plan && data.publication_window !== "expired" &&
            (data.publication_window === "collecting" || data.preview_job?.state === "dead" || data.preview_job?.state === "queued") &&
            <PreviewQueue path={path} data={data} refresh={() => status.refetch()} />}
          {data.requires_faculty && !published && <p>{data.approved ?
            "Faculty approval recorded." : "Faculty approval is required before publication."}</p>}
          {plan && <Review plan={plan} total={data.assignments.length} published={!!published} canReview={ready && !published && !confirming} />}
          {published ? null : !ready ? <>
            <p>{data.publication_window === "collecting"
              ? "Participants can still edit their choices. You can freeze the plan at the request cutoff."
              : "The publication window has closed. No offers can be issued."}</p>
            <button disabled={status.isFetching} onClick={() => status.refetch()}>Refresh status</button>
          </> : !plan ? <>
            <p>Review both strategies before anyone receives an offer. Check the coverage bound before publishing.</p>
            <button className="primary" disabled={action.isPending} onClick={load}>
              {data.phase === "frozen" ? "Review frozen plan" : "Freeze and preview"}
            </button>
          </> : confirming ? <div className="confirm-plan" role="group" aria-labelledby="publish-title" aria-describedby="publish-note">
            <h3 id="publish-title">Publish version {plan.version}?</h3>
            <p id="publish-note">{count ? `This makes ${count} private offers visible. Each group swaps only when everyone accepts.`
              : "This closes matching without issuing offers. Everyone keeps their original slot."} Publication is final.</p>
            <div className="heading">
              <button autoFocus disabled={action.isPending} onClick={() => {
                returnToPublish.current = true
                setConfirming(false)
              }}>Cancel</button>
              <button className="primary" disabled={action.isPending} onClick={() => action.mutate(plan)}>Confirm publication</button>
            </div>
          </div> : <div className="heading" id="plan-actions" tabIndex={-1} role="group" aria-label="Publication controls">
            <button disabled={action.isPending} onClick={load}>Reload plan</button>
            <button ref={publishButton} className="primary" disabled={action.isPending || action.isError || (data.requires_faculty && !data.approved)}
              onClick={() => setConfirming(true)}>Publish plan</button>
          </div>}
          {action.isPending && <p role="status">Updating round…</p>}
          {action.error && <p role="alert">{action.error.message}</p>}
        </section>}
        {data.assignments.length <= 18 && ready && !published && !cancelling && !confirming && <Simulation id={id} />}
        {cancellation.error && <p role="alert">{cancellation.error.message}</p>}
        {!published && !cancelling && !confirming &&
          <button ref={cancelButton} className="cancel-round" disabled={action.isPending}
            onClick={() => setCancelling(true)}>Cancel round</button>}
      </div>
      <RoundRoster id={id} data={data} />
    </div>
  </>
}
