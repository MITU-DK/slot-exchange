import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"

type Invitation = { id: string; expires_at: string }
type Sent = Invitation & { email: string }
type Received = Invitation & { organization: string }

function Expiry({ at }: { at: string }) {
  return <p>Expires <time dateTime={at}>{new Date(at).toLocaleString(undefined, {
    dateStyle: "medium", timeStyle: "short",
  })}</time></p>
}

export function InviteMembers({ organizationId, days }: { organizationId: string; days: number }) {
  const [open, setOpen] = useState(false)
  const [email, setEmail] = useState("")
  const [notice, setNotice] = useState("")
  const path = "/organizations/" + organizationId + "/invitations"
  const pending = useQuery({
    queryKey: ["sent-invites", organizationId], retry: false, gcTime: 0, enabled: open,
    queryFn: async ({ signal }): Promise<Sent[]> => (await api(path, { signal })).json(),
  })
  const change = useMutation({
    retry: false, gcTime: 0,
    mutationFn: (id?: string) => id ? api(path + "/" + id, { method: "DELETE" }) : api(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
    }),
    onMutate: () => setNotice(""),
    onSuccess: (_, id) => {
      if (!id) setEmail("")
      setNotice(id ? "Invitation revoked." : "Invitation created. Share the link privately.")
    },
    onSettled: async () => { await pending.refetch() },
  })
  async function copy(id: string) {
    try {
      await navigator.clipboard.writeText(window.location.origin + "/invitations?invite=" + id)
      setNotice("Invitation link copied.")
    } catch {
      setNotice("Ask the student to sign in and open Invitations.")
    }
  }
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Invite by institutional email</summary>
    <p>Invitations appear in the student’s account for {days} {days === 1 ? "day" : "days"}. No email is sent.</p>
    <form className="create-round" onSubmit={e => { e.preventDefault(); change.mutate(undefined) }}>
      <label>Google Workspace email<input required type="email" maxLength={254} value={email}
        placeholder="student@campus.edu" disabled={change.isPending}
        onChange={e => { setEmail(e.target.value); setNotice(""); change.reset() }} /></label>
      <button disabled={!email.trim() || change.isPending}>Create invitation</button>
    </form>
    <p role="status">{notice}</p>
    {change.error && <p role="alert">{change.error.message}</p>}
    {pending.error && <p role="alert">{pending.error.message} <button onClick={() => pending.refetch()}>Retry</button></p>}
    <ul>{pending.data?.map(item => <li key={item.id}>
      <strong>{item.email}</strong>
      <Expiry at={item.expires_at} />
      <div className="heading">
        <button onClick={() => copy(item.id)}>Copy invitation link</button>
        <button disabled={change.isPending} onClick={() => change.mutate(item.id)}>Revoke</button>
      </div>
    </li>)}</ul>
  </details>
}

export function InvitationInbox({ email }: { email?: string }) {
  const cache = useQueryClient()
  const selected = new URLSearchParams(window.location.search).get("invite")
  const inbox = useQuery({
    queryKey: ["invitation-inbox", email], retry: false, gcTime: 0, enabled: !!email,
    queryFn: async ({ signal }): Promise<Received[]> => (await api("/invitations", { signal })).json(),
  })
  const join = useMutation({
    gcTime: 0, retry: false,
    mutationFn: (item: Received) => api("/invitations/" + item.id + "/accept", { method: "POST" }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ["organizations"] })
      await inbox.refetch()
    },
  })
  return <section className="panel organizations">
    <div className="heading">
      <h2>Organization invitations</h2>
      {email && <button disabled={inbox.isFetching} onClick={() => inbox.refetch()}>Check again</button>}
    </div>
    {!email ? <p>To join by email, sign out and use the invited Google Workspace account.</p> :
      inbox.isPending ? <p role="status">Checking invitations…</p> :
      inbox.error ? <p role="alert">{inbox.error.message}</p> : <>
        <p>Signed in as {email}</p>
        {selected && selected !== join.variables?.id && !inbox.data.some(item => item.id === selected) ?
          <p role="status">That invitation is unavailable for this account. Check your account or ask for a new link.</p> :
          !inbox.data.length && !join.isSuccess && <p>No pending organization invitations.</p>}
        <ul>{inbox.data.map(item => <li className="heading" key={item.id}>
          <div><h3>{item.organization}</h3><Expiry at={item.expires_at} /></div>
          <button className="primary" disabled={join.isPending} onClick={() => join.mutate(item)}>
            Join {item.organization}
          </button>
        </li>)}</ul>
      </>}
    {join.error && <p role="alert">{join.error.message}</p>}
    {join.isSuccess && <p role="status">Joined {join.variables.organization}. <a href="/account/profile">See my organizations</a></p>}
  </section>
}
