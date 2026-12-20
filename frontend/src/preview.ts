export type Participant = { owner: string; slot: string; accepts: string[] }
export type Proposal = { cycles: string[][]; proposed_people: number }
type Preview = { pairs_first: Proposal; best: Proposal }

export async function preview(participants: Participant[], signal: AbortSignal): Promise<Preview> {
  const response = await fetch("/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ participants }),
    signal,
  })
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}))
    if (typeof detail === "string") throw new Error(detail)
    const issue = detail?.[0]
    const index = issue?.loc?.[2]
    if (typeof index === "number") throw new Error(`Row ${index + 1}: ${issue.msg}`)
    throw new Error("The preview service is unavailable.")
  }
  return response.json()
}
export const times = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
