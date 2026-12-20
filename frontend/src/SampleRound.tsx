import { useMutation } from "@tanstack/react-query"
import { api } from "./api"

// Gives a signed-in visitor a private six-person round to try a real exchange. The server limits how many each person gets.
export function SampleRound() {
  const create = useMutation({
    mutationFn: async (): Promise<string> => (await (await api("/rounds/sample", { method: "POST" })).json()).round_id,
    onSuccess: id => window.location.assign("/rounds/" + id),
  })
  return <section className="panel sample-round" aria-labelledby="sample-round-title">
    <h2 id="sample-round-title">Practice round</h2>
    <p>Try a real exchange with five simulated classmates. Your slot changes only if you accept.</p>
    <button className="primary" disabled={create.isPending} onClick={() => create.mutate()}>Try a live sample round</button>
    {create.isError && <p role="alert">{create.error.message}</p>}
    {create.isSuccess && <p role="status"><a href={"/rounds/" + create.data}>Open your sample round →</a></p>}
  </section>
}
