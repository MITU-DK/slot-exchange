import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"
import { activityTypes, type RoundDetails } from "./RoundContext"

type Template = RoundDetails & {
  teams: boolean; requires_faculty: boolean; id: string; title: string; section_id: string | null; shared: boolean; timed: boolean
}

export function Bookmark({ id, saved = false }: { id: string; saved?: boolean }) {
  const cache = useQueryClient()
  const change = useMutation({
    retry: false, gcTime: 0,
    mutationFn: (value: boolean) => api("/templates/" + id, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ saved: value }),
    }),
    onSuccess: () => cache.invalidateQueries({ queryKey: ["templates"] }),
  })
  const active = change.isSuccess ? change.variables : saved
  return <>
    <button type="button" disabled={change.isPending} onClick={() => change.mutate(!active)}>
      {active ? "Remove template" : "Save as template"}
    </button>
    {change.error && <p role="alert">{change.error.message}</p>}
    {change.isSuccess && active && <p role="status">Template saved for your next round.</p>}
  </>
}

export function Templates({ org, apply }: { org?: string; apply: (item: Template) => void }) {
  const [open, setOpen] = useState(false)
  const list = useQuery({
    queryKey: ["templates", org], enabled: open, retry: false, gcTime: 0,
    queryFn: async ({ signal }): Promise<Template[]> =>
      (await api("/templates" + (org ? "?organization_id=" + org : ""), { signal })).json(),
  })
  return <details className="templates" open={open} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Use a saved template</summary>
    <p>Replace the event details and slot options. Dates and participants stay as entered.</p>
    {list.isFetching && <p role="status">Loading templates…</p>}
    {list.error ? <p role="alert">{list.error.message} <button type="button" onClick={() => list.refetch()}>Retry</button></p> :
      list.data?.length === 0 ? <p>Save a template after creating a round.</p> :
      list.data?.map(item => <div className="template-row" key={item.id}>
        <div><strong>{item.title}</strong><p>{activityTypes[item.activity_type]} · {item.venue || "No venue"} · #{item.id.slice(0, 6)}</p></div>
        <button type="button" onClick={() => { apply(item); setOpen(false) }}>Use template</button>
        <Bookmark id={item.id} saved />
      </div>)}
  </details>
}
