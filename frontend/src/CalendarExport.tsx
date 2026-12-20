import { useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { api } from "./api"
import { googleAction, loadOAuth, type Calendar } from "./googleCalendar"

export function CalendarExport() {
  const [open, setOpen] = useState(false)
  const [progress, setProgress] = useState("")
  const data = useQuery({
    queryKey: ["calendar"], gcTime: 0, enabled: open, retry: false,
    queryFn: async ({ signal }): Promise<Calendar> => (await api("/calendar", { signal })).json(),
  })
  const load = useMutation({ mutationFn: loadOAuth, retry: false })
  const sync = useMutation({
    mutationFn: (disconnect: boolean) => googleAction(data.data!, disconnect, setProgress),
    retry: false, gcTime: 0, onMutate: () => setProgress("Waiting for Google…"),
    onSettled: () => data.refetch(),
  })
  const count = data.data?.events.length ?? 0
  return <details className="calendar-export" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Export calendar</summary>
    {data.isPending ? <p role="status">Checking finalized assignments…</p> :
      data.error ? <p role="alert">{data.error.message} <button onClick={() => data.refetch()}>Retry</button></p> :
      <>
        <p>{count} finalized {count === 1 ? "event" : "events"} across all weeks.
          Only your own timed assignments from fully settled rounds are included.</p>
        {count > 0 && <a href="/api/calendar/schedule.ics" download>Download calendar (.ics)</a>}
        {data.data.client_id && (count > 0 || data.data.calendar_id) && <>
          <p>Sync adds missing events to a separate Slot Exchange calendar in your Google account.
            It sends titles, venues, slots and times each time you choose to sync.</p>
          {!load.isSuccess ? <button disabled={load.isPending} onClick={() => load.mutate()}>Enable Google Calendar</button> :
            <div className="round-links">
              {count > 0 && <button disabled={sync.isPending} onClick={() => sync.mutate(false)}>Sync with Google</button>}
              {data.data.calendar_id && <button disabled={sync.isPending} onClick={() => sync.mutate(true)}>Revoke Google access</button>}
            </div>}
        </>}
        {load.error && <p role="alert">{load.error.message}</p>}
        {sync.isPending && <p role="status">{progress}</p>}
        {sync.error && <p role="alert">{sync.error.message}</p>}
        {sync.isSuccess && <p role="status">{sync.data}</p>}
      </>}
  </details>
}
