import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import sample from "../../examples/round.json"
import { Assignment, Choices, ResponseActions } from "./Participant"
import { preview, times } from "./preview"

const [me, ...others] = sample.participants
const choices = { available: times.slice(1), accepts: [] as string[], editable: true }

export function ParticipantDemo() {
  const [draft, setDraft] = useState<string[] | null>(null)
  const [outcome, setOutcome] = useState<"waiting" | "confirmed" | "declined" | "expired">()
  const match = useMutation({
    gcTime: 0,
    mutationFn: async (selected: string[]) => {
      if (!selected.length) return { message: "You opted out. Your slot stays the same." }
      const accepts = others.filter((_, i) => selected.includes(times[i + 1])).map(row => row.slot)
      const { best } = await preview([{ ...me, accepts }, ...others], new AbortController().signal)
      const cycle = best.cycles.find(group => group.includes(me.owner))
      if (!cycle) return { message: "The optimal plan has no offer for you. Try 10:30 or 10:00." }
      const donor = cycle[(cycle.indexOf(me.owner) + 1) % cycle.length]
      return { offered: times[sample.participants.findIndex(row => row.owner === donor)], size: cycle.length }
    },
  })
  const offer = match.data?.offered
  return <main id="main-content" tabIndex={-1} className="wrap account">
    <a href="/demo">← Compare plans</a>
    <h1>Participant demo</h1>
    <p>You’re A in the six-person sample. Try 10:30 for a direct swap or 10:00 for a three-way exchange.
      Responses are simulated and nothing is saved.</p>
    <section className="panel participant">
      <Assignment title="Mock interviews" slot={outcome === "confirmed" && offer ? offer : times[0]}
        proposed={!outcome || outcome === "waiting" ? offer : undefined} />
      {!match.data && <Choices round={choices} draft={draft} setDraft={setDraft} busy={match.isPending}
        demo submit={slots => match.mutate(slots)} />}
      {match.error && <p role="alert">{match.error.message}</p>}
      {match.data?.message && <p role="status">{match.data.message}</p>}
      {offer && !outcome && <>
        <p>{match.data?.size === 2 ? "Direct swap" : "Three-way exchange"} · Your slot changes only if everyone accepts.</p>
        <ResponseActions busy={false} respond={decision => setOutcome(decision === "accept" ? "waiting" : "declined")} />
      </>}
      {outcome === "waiting" && <>
        <p role="status">You accepted. Simulate the other responses.</p>
        <div className="choice-actions">
          <button className="primary" onClick={() => setOutcome("confirmed")}>Everyone accepts</button>
          <button onClick={() => setOutcome("declined")}>Someone declines</button>
          <button onClick={() => setOutcome("expired")}>Deadline passes</button>
        </div>
      </>}
      {outcome === "confirmed" && <p role="status">Exchange confirmed. Your new slot is shown above.</p>}
      {outcome === "declined" && <p role="status">Exchange declined. Everyone keeps their slot.</p>}
      {outcome === "expired" && <p role="status">Offer expired. Everyone keeps their slot.</p>}
      {match.data && <button onClick={() => { match.reset(); setOutcome(undefined); setDraft(null) }}>Start over</button>}
    </section>
  </main>
}
