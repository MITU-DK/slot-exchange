import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api } from "./api"

type Metrics = {
  failed_previews: number
  late_previews: number
  late_expiries: number
  late_notifications: number
}

export function OrganizationHealth({ org }: { org: string }) {
  const [open, setOpen] = useState(false)
  const query = useQuery({
    queryKey: ["health", org], enabled: open, refetchInterval: open ? 15000 : false, gcTime: 0, retry: false,
    queryFn: async ({ signal }): Promise<Metrics> =>
      (await api("/organizations/" + org + "/health", { signal })).json(),
  })
  const data = query.data
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Background tasks</summary>
    {open && <div className="access-history">
      {query.error ? <p role="alert">Couldn’t check background tasks. {query.error.message}</p> :
        !data ? <p role="status">Checking tasks…</p> :
          Object.values(data).some(count => count > 0) ? <div role="alert">
            {data.failed_previews > 0 && <p>Failed previews · {data.failed_previews}. Organizers can retry from Manage round.</p>}
            {data.late_previews > 0 && <p>Overdue previews · {data.late_previews}</p>}
            {data.late_expiries > 0 && <p>Pending expiry checks · {data.late_expiries}</p>}
            {data.late_notifications > 0 && <p>Delayed inbox updates · {data.late_notifications}</p>}
          </div> : <p role="status">No failed or overdue tasks.</p>}
      <p>Delays over 30 seconds appear here. Checks refresh every 15 seconds.</p>
      <button disabled={query.isFetching} onClick={() => query.refetch()}>Check now</button>
    </div>}
  </details>
}
