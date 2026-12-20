import { useMutation } from "@tanstack/react-query"
import { api } from "./api"

// The code travels in the URL fragment, so it never reaches server logs. Claiming needs a press of the button,
// which keeps a link preview or a stray page load from using up the single-use link.
export function JoinSeat() {
  const code = window.location.hash.slice(1)
  const claim = useMutation({
    mutationFn: async (): Promise<string> =>
      (await (await api("/rounds/join", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }) })).json()).round_id,
    onSuccess: id => window.location.assign("/rounds/" + id),
  })
  if (!code) return <section className="panel">
    <h1>Join a round</h1>
    <p role="alert">This link has no code. Ask your organizer to send the join link again.</p>
  </section>
  return <section className="panel">
    <h1>Join a round</h1>
    <p>Your organizer assigned you a slot. Claim it with this account to see it and choose which slots you would swap for.</p>
    <button className="primary" disabled={claim.isPending || claim.isSuccess} onClick={() => claim.mutate()}>Claim my slot</button>
    {claim.isError && <p role="alert">{claim.error.message}</p>}
    {claim.isSuccess && <p role="status">Slot claimed. Opening your round…</p>}
  </section>
}
