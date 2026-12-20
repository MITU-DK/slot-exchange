import { useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { api } from "./api"

type Match = { listing: string; slot: string }
type Offer = { id: string; size: number; slot: string; supported: boolean; count: number; alternatives: Match[] }
type Board = { joined: false } | { joined: true; matches: Match[]; offers: Offer[] }

export function Market({ id }: { id: string }) {
  const [open, setOpen] = useState(false)
  const path = "/rounds/" + id + "/market"
  const query = useQuery({
    queryKey: ["market", id], enabled: open, gcTime: 0, retry: false, refetchInterval: open ? 15000 : false,
    queryFn: async ({ signal }): Promise<Board> => (await api(path, { signal })).json(),
  })
  const send = useMutation({
    gcTime: 0, retry: false,
    mutationFn: (input: { action: string; listing?: string; offer?: string }) => api(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
    }),
    onSettled: () => query.refetch(),
  })
  const board = query.data
  return <details className="market" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Private exchange market</summary>
    <p>Join to show compatible students your slot. Joining can reveal a mutual preference.
      Names and rankings stay private. Changing saved choices removes your listing and offers.</p>
    <p>Unanimous interest breaks ties after participation and rankings. You’ll still vote on the published offer.</p>
    {query.isPending ? <p role="status">Checking offers…</p> :
      query.error ? <p role="alert">{query.error.message} <button onClick={() => query.refetch()}>Retry</button></p> :
      <fieldset disabled={send.isPending}>
        {!board?.joined ? <button onClick={() => send.mutate({ action: "join" })}>Join market</button> : <>
          <div className="round-links">
            <button onClick={() => query.refetch()}>Refresh market</button>
            <button onClick={() => send.mutate({ action: "leave" })}>Leave market</button>
          </div>
          {board.offers.map(offer => <article key={offer.id}>
            <h3>{offer.size === 2 ? "Pair offer" : "Three-way counteroffer"} · You receive {offer.slot}</h3>
            <p>{offer.count} of {offer.size} interested</p>
            {!offer.supported && <button onClick={() => send.mutate({ action: "support", offer: offer.id })}>
              Support offer</button>}
            <button onClick={() => send.mutate({ action: "dismiss", offer: offer.id })}>Close offer</button>
            {offer.alternatives.map(item => <button key={item.listing}
              onClick={() => send.mutate({ action: "counter", listing: item.listing, offer: offer.id })}>
              Counter for {item.slot} in a three-way exchange</button>)}
          </article>)}
          <h3>Compatible slots</h3>
          {!board.matches.length && <p>No mutual pair available right now.</p>}
          {board.matches.map(match => <button key={match.listing}
            onClick={() => send.mutate({ action: "offer", listing: match.listing })}>
            Propose swap for {match.slot}</button>)}
        </>}
      </fieldset>}
    {send.error && <p role="alert">{send.error.message}</p>}
  </details>
}
