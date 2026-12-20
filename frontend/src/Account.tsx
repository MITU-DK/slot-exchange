import { JoinSeat } from "./JoinSeat"
import type { GoogleOAuth } from "./googleCalendar"
import { InvitationInbox } from "./Invitations"
import { Organizations, OrganizationRound } from "./Organizations"
import { Header } from "./Header"
import { CreateRound } from "./CreateRound"
import { ManageRound } from "./ManageRound"
import { MyRound } from "./Participant"
import { api } from "./api"
import { exchangeView, MyRounds, RosterId, viewTitles, type RoundView } from "./MyRounds"
import "./account.css"
import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

type Session = { subject: string; can_create: boolean; workspace_email?: string } | { client_id: string; nonce: string }
declare global {
  interface Window {
    google?: { accounts: { oauth2?: GoogleOAuth; id: {
      initialize: (config: {
        client_id: string; nonce: string; callback: (token: { credential: string }) => void
      }) => void
      renderButton: (element: HTMLElement, options: { theme: string }) => void
    } } }
  }
}

function SignIn({ session, invited, onSignedIn }: {
  session: Extract<Session, { nonce: string }>
  invited: boolean
  onSignedIn: () => void
}) {
  const [loading, setLoading] = useState(true)
  const [verifying, setVerifying] = useState(false)
  const target = useRef<HTMLDivElement>(null)
  const [error, setError] = useState("")
  useEffect(() => {
    const script = document.createElement("script")
    script.src = "https://accounts.google.com/gsi/client"
    script.onerror = () => setError("Couldn’t load Google sign-in.")
    script.onload = () => {
      if (!target.current) return
      if (!window.google) return setError("Google sign-in is unavailable.")
      const identity = window.google.accounts.id
      identity.initialize({
        ...session,
        callback: async ({ credential }) => {
          setVerifying(true)
          try {
            await api("/auth/google", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Login-Nonce": session.nonce },
              body: JSON.stringify({ credential }),
            })
            onSignedIn()
          } catch {
            setVerifying(false)
            setError("Sign-in failed or expired.")
          }
        },
      })
      identity.renderButton(target.current, { theme: "outline" })
      setLoading(false)
    }
    document.head.append(script)
    return () => script.remove()
  }, [session, onSignedIn])
  return <section className="panel login-panel">
    <h1>{invited ? "Open your round" : "Sign in to Slot Exchange"}</h1>
    <p>{invited ? "Use the Google account on your invitation. You’ll return to this round after signing in." :
      "View your assigned slots, choose alternatives and respond to swap offers."}</p>
    {!error && (loading || verifying) && <p role="status">{verifying ? "Verifying your account…" : "Loading Google sign-in…"}</p>}
    <div hidden={!!error || verifying} ref={target} />
    {error && <p role="alert">{error} <button onClick={() => window.location.reload()}>Retry</button></p>}
    <a href="/demo">Explore the demo without signing in →</a>
  </section>
}

type AccountProps = { section: RoundView | "invitations" | "profile"; roundId?: string; manage: boolean; creating: boolean; joining?: boolean }

export function Account(props: AccountProps) {
  const cache = useQueryClient()
  const [generation, setGeneration] = useState(0)
  const channel = useRef<BroadcastChannel | null>(null)
  useEffect(() => {
    // Discard private queries and unsaved form state before checking the new identity.
    const reset = () => {
      cache.clear()
      setGeneration(value => value + 1)
    }
    if (window.BroadcastChannel) {
      channel.current = new window.BroadcastChannel("slot-session")
      channel.current.onmessage = reset
    }
    window.addEventListener("slot-session-expired", reset)
    return () => {
      channel.current?.close()
      window.removeEventListener("slot-session-expired", reset)
    }
  }, [cache])
  return <SessionView key={generation} {...props} notify={() => channel.current?.postMessage("changed")} />
}

function SessionView({ section, roundId, manage, creating, joining, notify }: AccountProps & { notify: () => void }) {
  const cache = useQueryClient()
  const session = useQuery({
    queryKey: ["session"], retry: false, gcTime: 0, refetchOnWindowFocus: false,
    queryFn: async (): Promise<Session> => (await api("/auth/session")).json(),
  })
  const logout = useMutation({
    mutationFn: () => api("/auth/session", { method: "DELETE" }),
    onSuccess: () => {
      notify()
      cache.clear()
      window.location.replace("/")
    },
  })
  const organization = new URLSearchParams(window.location.search).get("organization")
  const signedIn = session.isSuccess && "subject" in session.data
  const overview = signedIn && !creating && !joining && !roundId && section === "rounds"
  const fromInvite = roundId && !manage && new URLSearchParams(window.location.search).get("from") === "invitations"
  const origin = roundId && !manage ? exchangeView(new URLSearchParams(window.location.search).get("from")) : null
  const current = fromInvite ? "invitations" : section === "profile" || section === "invitations" ? section : "rounds"
  const back = fromInvite ? "/invitations" : origin ? "/account/" + origin : "/account"
  return <>
    {signedIn ? <Header>
      <nav aria-label="Main" className="account-nav">
        <a href="/account" aria-current={current === "rounds" ? "page" : undefined}>My rounds</a>
        <a href="/invitations" aria-current={current === "invitations" ? "page" : undefined}>Invitations</a>
        <a href="/account/profile" aria-current={current === "profile" ? "page" : undefined}>Account</a>
      </nav>
      <button className="sign-out" disabled={logout.isPending} onClick={() => logout.mutate()}>Sign out</button>
    </Header> : <Header />}
    <main id="main-content" tabIndex={-1} className={manage ? "wrap account organizer" : overview ? "wrap account dashboard" : "wrap account"}>
    {session.isPending ? <p role="status">Checking sign-in…</p> :
      session.error?.message === "Google sign-in is not configured" ? <section className="panel">
        <h1>Sign-in is unavailable</h1>
        <p role="status">Google sign-in hasn’t been set up on this server. You can still try a sample round without an account.</p>
        <a className="primary" href="/demo">Try the demo</a>
      </section> :
      session.error ? <p role="alert">{session.error.message} <button onClick={() => session.refetch()}>Retry</button></p> :
      "nonce" in session.data ? <SignIn session={session.data} invited={!!roundId} onSignedIn={() => { notify(); void session.refetch() }} /> :
      <>
        {(creating || roundId) && <a className="round-back" href={back}>
          ← Back to {fromInvite ? "invitations" : origin ? viewTitles[origin].toLowerCase() : "my rounds"}
        </a>}
        {overview && <div className="heading dashboard-heading">
          <h1>My rounds</h1>
          {session.data.can_create && <a className="primary" href="/rounds/new"><span aria-hidden="true">+</span>New round</a>}
        </div>}
        {!manage && !overview && !roundId && !joining && <h1>{creating ? "New round" :
          section === "profile" ? "Your account" : section === "invitations" ? "Invitations" : viewTitles[section]}</h1>}
        {section === "invitations" && <InvitationInbox email={session.data.workspace_email} />}
        {logout.error && <p role="alert">{logout.error.message}</p>}
        {joining ? <JoinSeat /> : creating && organization !== null ? <OrganizationRound id={organization} subject={session.data.subject} /> :
          creating ? session.data.can_create ? <CreateRound key={session.data.subject} subject={session.data.subject} /> :
          <p role="alert">This account cannot create rounds. <a href="/account">Return to your account</a></p> :
          manage && roundId ? <ManageRound id={roundId} /> : roundId ? <MyRound key={session.data.subject} subject={session.data.subject} id={roundId} /> :
          section === "profile" ? <>
            <RosterId subject={session.data.subject} />
            <Organizations canCreate={session.data.can_create} />
          </> :
          <MyRounds view={section} canCreate={session.data.can_create} key={session.data.subject} subject={session.data.subject} />}
      </>}
    </main>
  </>
}
