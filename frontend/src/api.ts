import { describeProblem } from "./problem"

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api(path: string, options?: RequestInit) {
  const response = await fetch("/api" + path, { ...options, cache: "no-store" })
  if (response.status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new window.Event("slot-session-expired"))
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new ApiError(response.status, describeProblem(error?.detail))
  }
  return response
}
