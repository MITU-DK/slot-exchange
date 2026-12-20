import { ApiAccess } from "./ApiAccess"
import { Analytics } from "./Analytics"
import { OrganizationHealth } from "./OrganizationHealth"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"
import { sectionName, type AcademicSection } from "./Sections"

type Entry = {
  id: number
  occurred_at: string
  actor: string
  action: string
  target: string
  academic: AcademicSection | null
}

function History({ org }: { org: string }) {
  const [cursors, setCursors] = useState<number[]>([])
  const before = cursors.at(-1)
  const history = useQuery({
    queryKey: ["history", org, before], gcTime: 0, retry: false,
    queryFn: async ({ signal }): Promise<Entry[]> => {
      const url = "/organizations/" + org + "/history" + (before ? "?before=" + before : "")
      return (await api(url, { signal })).json()
    },
  })
  const entries = history.data ?? []
  return <div className="access-history">
    <p>Includes access and settings changes recorded since history was enabled.</p>
    <button disabled={history.isFetching} onClick={() => before ? setCursors([]) : history.refetch()}>
      {before ? "Latest changes" : "Refresh history"}
    </button>
    {history.isPending ? <p role="status">Loading changes…</p> :
      history.error ? <p role="alert">{history.error.message} <button onClick={() => history.refetch()}>Retry</button></p> :
      entries.length ? <ol>{entries.map(entry => <li key={entry.id}>
        <strong>{entry.action}</strong> · {entry.target}
        {entry.academic && <p>{sectionName(entry.academic)}</p>}
        <p>By <code>{entry.actor}</code> · <time dateTime={entry.occurred_at}>
          {new Date(entry.occurred_at).toLocaleString()}
        </time></p>
      </li>)}</ol> : <p>No {before ? "older " : ""}changes recorded.</p>}
    {!!before && <button onClick={() => setCursors(cursors.slice(0, -1))}>Newer</button>}
    {entries.length === 25 && <button onClick={() => setCursors([...cursors, entries[entries.length - 1].id])}>Older</button>}
  </div>
}

export function OrganizationSettings({ org }: { org: { id: string; name: string; invitation_days: number } }) {
  const [open, setOpen] = useState(false)
  const cache = useQueryClient()
  const save = useMutation({
    retry: false, gcTime: 0,
    mutationFn: (form: HTMLFormElement) => {
      const data = new FormData(form)
      return api("/organizations/" + org.id + "/settings", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: data.get("name"), invitation_days: Number(data.get("days")) }),
      })
    },
    onSuccess: () => Promise.all(["organizations", "history", "my-rounds"].map(key =>
      cache.invalidateQueries({ queryKey: [key] }))),
  })
  return <>
    <details>
      <summary>Organization settings</summary>
      <form className="create-round" onChange={() => save.reset()}
        onSubmit={e => { e.preventDefault(); save.mutate(e.currentTarget) }}>
        <fieldset disabled={save.isPending}>
          <label>Display name<input name="name" required pattern=".*\S.*" maxLength={100} defaultValue={org.name} /></label>
          <label>Days to accept new invitations<input name="days" type="number" required min={1} max={30}
            defaultValue={org.invitation_days} /></label>
          <p>Choose 1 to 30 days. Existing invitations keep their deadlines.</p>
          <button>Save settings</button>
        </fieldset>
        {save.error && <p role="alert">{save.error.message}</p>}
        {save.isSuccess && <p role="status">Settings saved.</p>}
      </form>
    </details>
    <OrganizationHealth org={org.id} />
    <Analytics org={org.id} />
    <ApiAccess org={org.id} />
    <details onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>Access history</summary>
      {open && <History org={org.id} />}
    </details>
  </>
}
