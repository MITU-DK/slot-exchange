import { useEffect, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"

export function LiveUpdates({ id, view }: { id: string; view: "me" | "status" | "inbox" }) {
  const cache = useQueryClient()
  const [offline, setOffline] = useState(false)

  useEffect(() => {
    let stopped = false
    let delay = 1000
    let retry: number | undefined
    let socket: WebSocket
    const key = view === "inbox" ? ["my-rounds", id] : [view === "me" ? "round" : "status", id]

    function connect() {
      const url = new URL(view === "inbox" ? "/api/rounds/events/inbox" : `/api/rounds/${id}/events/${view}`, window.location.href)
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
      socket = new window.WebSocket(url)
      socket.onmessage = event => {
        if (stopped || event.data !== "refresh") return
        delay = 1000
        setOffline(false)
        // The first signal after every handshake also reconciles missed changes.
        void cache.invalidateQueries({ queryKey: key })
      }
      socket.onclose = event => {
        if (stopped) return
        if (event.code === 1008) {
          void cache.invalidateQueries({ queryKey: key })
          void cache.invalidateQueries({ queryKey: ["session"] })
          return
        }
        // A refused handshake can surface as 1006 after access is revoked.
        if (view === "status") void cache.invalidateQueries({ queryKey: key })
        setOffline(true)
        retry = window.setTimeout(connect, delay)
        delay = Math.min(delay * 2, 30000)
      }
    }

    connect()
    return () => {
      stopped = true
      window.clearTimeout(retry)
      socket.close()
    }
  }, [id, view, cache])

  return offline ? <p role="status">Live updates interrupted. Reconnecting…</p> : null
}
