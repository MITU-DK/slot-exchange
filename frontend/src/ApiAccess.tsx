import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"

type Key = { id: string; label: string; scope: string; expires_at: string }
type Webhook = { configured: boolean; enabled: boolean; queued: number; failed: number }

function Access({ org }: { org: string }) {
  const root = "/organizations/" + org
  const cache = useQueryClient()
  const [confirm, setConfirm] = useState<string>()
  const [secret, setSecret] = useState<string>()
  const queryKey = ["api-access", org]
  const access = useQuery({
    queryKey, gcTime: 0, retry: false,
    queryFn: async ({ signal }): Promise<{ keys: Key[]; webhook: Webhook }> => {
      const keys = await api(root + "/keys", { signal })
      const webhook = await api(root + "/webhook", { signal })
      return { keys: await keys.json(), webhook: await webhook.json() }
    },
  })
  const change = useMutation({
    gcTime: 0, retry: false,
    mutationFn: async (request: { path: string; method: string; data?: object }) => {
      const response = await api(root + request.path, {
        method: request.method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(request.data),
      })
      if (request.method === "POST") setSecret((await response.json()).token)
    },
    onSuccess: () => {
      setConfirm(undefined)
      return cache.invalidateQueries({ queryKey })
    },
  })
  if (access.isPending) return <p role="status">Checking integrations…</p>
  const webhook = access.data?.webhook
  return <div className="access-history">
    <p>Use a separate key for each campus integration. Keys expire after 30 days.</p>
    {secret && <div className="key-secret">
      <label>Copy this key now. It won’t be shown again.
        <input readOnly value={secret} autoComplete="off" onFocus={e => e.target.select()} />
      </label>
      <button onClick={() => setSecret(undefined)}>Hide key</button>
    </div>}
    {access.error ? <p role="alert">{access.error.message} <button onClick={() => access.refetch()}>Retry</button></p> :
      !secret && <form className="create-round" onSubmit={event => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        change.mutate({ path: "/keys", method: "POST", data: { label: form.get("label"), scope: form.get("scope") } })
      }}>
        <fieldset disabled={change.isPending}>
          <label>Key name<input name="label" required maxLength={60} pattern=".*\S.*" /></label>
          <label>Permission<select name="scope">
            <option value="rounds:read">Round status and deadlines</option>
            <option value="reports:read">Semester reports</option>
            <option value="rosters:write">Create rounds from campus rosters</option>
          </select></label>
          <small>Roster write access opens rounds under your account. Use PUT /api/v1/rosters/{"{event UUID}"} with the same ID for retries.</small>
          <button>Create API key</button>
        </fieldset>
      </form>}
    {change.error && <p role="alert">{change.error.message}</p>}
    {!secret && access.data?.keys.map(key => <div key={key.id} className="key-row">
      <strong>{key.label}</strong>
      <p>{key.scope} · Expires {new Date(key.expires_at).toLocaleDateString()}</p>
      {confirm === key.id ? <>
        <p>Revoking this key will stop its integration immediately.</p>
        <button onClick={() => setConfirm(undefined)}>Keep key</button>
        <button disabled={change.isPending}
          onClick={() => change.mutate({ method: "DELETE", path: "/keys/" + key.id })}>Confirm revocation</button>
      </> : <button onClick={() => setConfirm(key.id)}>Revoke {key.label}</button>}
    </div>)}
    <div className="key-row">
      <strong>Publication webhook</strong>
      {webhook && (webhook.configured || webhook.enabled ? <>
        <p>Sends signed round IDs and versions to the configured campus receiver on publication.
          Disabling cancels queued deliveries. A request in progress may still arrive.</p>
        <p>{webhook.queued} queued · {webhook.failed} failed</p>
        <button disabled={change.isPending} onClick={() => change.mutate({
          method: "PUT", path: "/webhook", data: { enabled: !webhook.enabled },
        })}>{webhook.enabled ? "Disable webhook" : "Enable webhook"}</button>
      </> : <p>No receiver configured for this organization.</p>)}
    </div>
    <a href="/demo">Try the synthetic sandbox</a> · <a href="/api/v1/sandbox">Sample JSON</a> · <a href="/api/docs">API documentation</a>
  </div>
}

export function ApiAccess({ org }: { org: string }) {
  const [open, setOpen] = useState(false)
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>API access</summary>
    {open && <Access org={org} />}
  </details>
}
