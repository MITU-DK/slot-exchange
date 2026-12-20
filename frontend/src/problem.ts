export const GENERIC_PROBLEM = "Request failed. Try again."

type Issue = { loc?: unknown; msg?: unknown }

// FastAPI sends a string for errors it raises itself and a list for request validation failures.
export function describeProblem(detail: unknown): string {
  if (typeof detail === "string") return detail
  if (!Array.isArray(detail)) return GENERIC_PROBLEM
  const lines = (detail as Issue[]).flatMap(issue => {
    if (typeof issue?.msg !== "string" || !issue.msg) return []
    const message = issue.msg.replace(/^Value error, /, "")
    const path = Array.isArray(issue.loc) ? issue.loc.slice(1) : []
    const row = path.find((part): part is number => typeof part === "number")
    const field = [...path].reverse().find((part): part is string => typeof part === "string")
    const where = [row === undefined ? "" : `Row ${row + 1}`, field ?? ""].filter(Boolean).join(", ")
    return [where ? `${where}: ${message}` : message]
  })
  if (!lines.length) return GENERIC_PROBLEM
  const shown = lines.slice(0, 3).join("; ")
  return lines.length > 3 ? `${shown} (and ${lines.length - 3} more)` : shown
}
