import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { api } from "./api"

export type AcademicSection = {
  id: string
  department: string
  semester: string
  course: string
  section: string
}

export function sectionName(item: AcademicSection) {
  return [item.department, item.semester, item.course, "Section " + item.section].join(" · ")
}

export function useSections(org?: string) {
  return useQuery({
    queryKey: ["sections", org], enabled: !!org, gcTime: 0, retry: false,
    queryFn: async ({ signal }): Promise<AcademicSection[]> =>
      (await api("/organizations/" + org + "/sections", { signal })).json(),
  })
}

export function Sections({ org }: { org: string }) {
  const [open, setOpen] = useState(false)
  const sections = useSections(open ? org : undefined)
  const cache = useQueryClient()
  const create = useMutation({
    retry: false, gcTime: 0,
    mutationFn: async (form: HTMLFormElement) => {
      await api("/organizations/" + org + "/sections", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(form))),
      })
      form.reset()
    },
    onSuccess: () => cache.invalidateQueries({ queryKey: ["sections", org] }),
  })
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Academic sections</summary>
    {sections.error && <p role="alert">{sections.error.message} <button onClick={() => sections.refetch()}>Retry</button></p>}
    <ul>{sections.data?.map(section => <li key={section.id}><span>{sectionName(section)}</span><SectionAccess org={org} section={section.id} /></li>)}</ul>
    <form className="create-round" onSubmit={e => { e.preventDefault(); create.mutate(e.currentTarget) }}>
      <fieldset disabled={create.isPending}>
        <div className="dates">
          <label>Department<input required name="department" maxLength={80} /></label>
          <label>Semester<input required name="semester" maxLength={40} placeholder="Spring 2027" /></label>
          <label>Course<input required name="course" maxLength={100} /></label>
          <label>Section<input required name="section" maxLength={40} /></label>
        </div>
        <button>Add section</button>
      </fieldset>
      {create.error && <p role="alert">{create.error.message}</p>}
    </form>
  </details>
}

type Delegate = { id: string; subject: string; role: "faculty" | "coordinator" }

function SectionAccess({ org, section }: { org: string; section: string }) {
  const [open, setOpen] = useState(false)
  const path = "/organizations/" + org + "/sections/" + section + "/delegates"
  const cache = useQueryClient()
  const queryKey = ["delegates", org, section]
  const list = useQuery({
    queryKey, enabled: open, gcTime: 0, retry: false,
    queryFn: async ({ signal }): Promise<Delegate[]> => (await api(path, { signal })).json(),
  })
  const change = useMutation({
    retry: false, gcTime: 0,
    mutationFn: async (input: HTMLFormElement | string) => {
      if (typeof input === "string") {
        await api(path + "/" + input, { method: "DELETE" })
      } else {
        await api(path, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(Object.fromEntries(new FormData(input))),
        })
        input.reset()
      }
    },
    onSettled: () => cache.invalidateQueries({ queryKey }),
  })
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Section access</summary>
    <p>Faculty can view rosters and progress for all rounds in this section.
      Coordinators can also download final schedules.</p>
    {list.isFetching && <p role="status">Checking access…</p>}
    {list.error ? <p role="alert">{list.error.message} <button onClick={() => list.refetch()}>Retry</button></p> :
      list.data?.length === 0 ? <p>No delegated access.</p> :
      list.data?.map(item => <p key={item.id}>
        <code>{item.subject}</code> · {item.role}{" "}
        <button disabled={change.isPending} onClick={() => change.mutate(item.id)}
          aria-label={"Revoke access for " + item.subject}>Revoke</button>
      </p>)}
    <form className="create-round" onSubmit={e => { e.preventDefault(); change.mutate(e.currentTarget) }}>
      <fieldset disabled={change.isPending}>
        <label>Member email or roster ID<input required name="subject" maxLength={255} /></label>
        <label>Section role<select name="role">
          <option value="faculty">Faculty</option>
          <option value="coordinator">Coordinator</option>
        </select></label>
        <button>Grant access</button>
      </fieldset>
      {change.error && <p role="alert">{change.error.message}</p>}
    </form>
  </details>
}
