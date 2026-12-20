import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { api } from "./api"

// Each link is single-use and replaces the previous link for that seat. It stops working once the round is frozen.
export function JoinLinks({ id, owners }: { id: string; owners: string[] }) {
  const [owner, setOwner] = useState("")
  const [notice, setNotice] = useState("")
  const make = useMutation({
    mutationFn: async (): Promise<{ owner: string; code: string }> => (await api("/rounds/" + id + "/join-links", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ owner }) })).json(),
    onSuccess: () => setNotice(""),
  })
  const url = make.data ? window.location.origin + "/join#" + make.data.code : ""
  async function copy() {
    try {
      await window.navigator.clipboard.writeText(url)
      setNotice("Join link copied.")
    } catch {
      setNotice("Select the link and copy it manually.")
    }
  }
  return <div className="invite">
    <h3>Join links</h3>
    <p>Send each student their own single-use link. It works until the round is frozen.</p>
    <label>Seat
      <input list={"seats-" + id} value={owner} placeholder="Roster ID" autoComplete="off"
        onChange={event => { setOwner(event.target.value); make.reset() }} />
    </label>
    <datalist id={"seats-" + id}>{owners.map(name => <option key={name} value={name} />)}</datalist>
    <button disabled={make.isPending || !owners.includes(owner)} onClick={() => make.mutate()}>Make join link</button>
    {make.isError && <p role="alert">{make.error.message}</p>}
    {make.isSuccess && <div className="heading">
      <input readOnly aria-label={"Join link for " + make.data.owner} value={url} onFocus={event => event.target.select()} />
      <button onClick={copy}>Copy link</button>
    </div>}
    <p role="status">{notice}</p>
  </div>
}
