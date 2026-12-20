import { OrganizationSettings } from "./OrganizationSettings"
import { Sections } from "./Sections"
import { InviteMembers } from "./Invitations"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"
import { CreateRound } from "./CreateRound"

type Organization = { invitation_days: number; id: string; name: string; role: "admin" | "organizer" | "member" }
const roles = { admin: "Administrator", organizer: "Organizer", member: "Member" }

function useMemberships() {
  return useQuery({
    queryKey: ["organizations"], retry: false, gcTime: 0,
    queryFn: async ({ signal }): Promise<Organization[]> =>
      (await api("/organizations", { signal })).json(),
  })
}

function AddMember({ organization }: { organization: Organization }) {
  const [subject, setSubject] = useState("")
  const [role, setRole] = useState("member")
  const add = useMutation({
    retry: false, gcTime: 0,
    mutationFn: () => api("/organizations/" + organization.id + "/members", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ subject: subject.trim(), role }),
    }),
    onSuccess: () => { setSubject(""); setRole("member") },
  })
  return <details>
    <summary>Add a member</summary>
    <form className="create-round" onSubmit={e => { e.preventDefault(); add.mutate() }}>
      <fieldset disabled={add.isPending}>
        <label>Roster ID<input value={subject} required maxLength={255}
          onChange={e => { setSubject(e.target.value); add.reset() }} /></label>
        <label>Role<select value={role} onChange={e => { setRole(e.target.value); add.reset() }}>
          <option value="member">Member</option>
          <option value="organizer">Organizer</option>
        </select></label>
        <p>{role === "organizer" ? "Can create and manage their own rounds in this organization."
          : "Can participate in rounds when assigned a slot."}</p>
        <button disabled={!subject.trim()}>Add member</button>
      </fieldset>
    </form>
    {add.error && <p role="alert">{add.error.message}</p>}
    {add.isSuccess && <p role="status">Member added to {organization.name}.</p>}
  </details>
}

export function Organizations({ canCreate }: { canCreate: boolean }) {
  const cache = useQueryClient()
  const memberships = useMemberships()
  const [name, setName] = useState("")
  const create = useMutation({
    retry: false,
    mutationFn: () => api("/organizations", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    }),
    onSuccess: () => {
      setName("")
      return cache.invalidateQueries({ queryKey: ["organizations"] })
    },
  })
  return <section className="panel organizations">
    <h2>Organizations</h2>
    {memberships.isPending ? <p role="status">Loading organizations…</p> :
      memberships.error ? <p role="alert">{memberships.error.message} <button onClick={() => memberships.refetch()}>Retry</button></p> :
      !memberships.data.length ? <p>You haven’t joined an organization yet.</p> :
      <ul>{memberships.data.map(org => <li key={org.id}>
        <div className="heading">
          <div><h3>{org.name}</h3><p>{roles[org.role]}</p></div>
          {org.role !== "member" && <a href={"/rounds/new?organization=" + org.id}>New round</a>}
        </div>
        {org.role === "admin" && <>
          <InviteMembers organizationId={org.id} days={org.invitation_days} />
          <AddMember organization={org} />
          <Sections org={org.id} />
          <OrganizationSettings org={org} />
        </>}
      </li>)}</ul>}
    {canCreate && <form className="create-round" onSubmit={e => { e.preventDefault(); create.mutate() }}>
      <label>Organization name<input maxLength={100} required value={name} disabled={create.isPending}
        onChange={e => { setName(e.target.value); create.reset() }} /></label>
      <button disabled={!name.trim() || create.isPending}>Create organization</button>
      {create.error && <p role="alert">{create.error.message}</p>}
    </form>}
  </section>
}

export function OrganizationRound({ id, subject }: { id: string; subject: string }) {
  const memberships = useMemberships()
  if (memberships.isPending) return <p role="status">Checking access…</p>
  if (memberships.error) return <p role="alert">{memberships.error.message} <button onClick={() => memberships.refetch()}>Retry</button></p>
  const org = memberships.data.find(item => item.id === id)
  if (!org || org.role === "member") return <p role="alert">You cannot create rounds in this organization.</p>
  return <CreateRound subject={subject} organization={org} />
}
