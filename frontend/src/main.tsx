import { Privacy } from "./Privacy"
import { Header } from "./Header"
import { createRoot } from "react-dom/client"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { exchangeView, viewTitles } from "./MyRounds"
import { Account } from "./Account"
import { ParticipantDemo } from "./ParticipantDemo"
import { Demo } from "./Demo"
import { Home } from "./Home"
import "./style.css"
import "./home.css"

const client = new QueryClient()
const path = window.location.pathname.replace(/\/+$/, "") || "/"
const round = path.match(/^\/rounds\/([a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12})(\/manage)?$/i)
const creating = path === "/rounds/new"
const section = exchangeView(path) ?? (path === "/invitations" ? "invitations" : path === "/account/profile" ? "profile" : "rounds")
const joining = path === "/join"
const privatePage = creating || joining || path === "/account" || !!round || section !== "rounds"

function page() {
  if (path === "/") return { title: "Campus slot swaps", content: <Home /> }
  if (path === "/privacy") return { title: "Privacy", content: <Privacy /> }
  if (path === "/demo/participant") return { title: "Participant demo", content: <ParticipantDemo /> }
  if (path === "/demo") return { title: "Interactive demo", content: <Demo /> }
  if (privatePage) return {
    title: joining ? "Join a round" : creating ? "New round" : round ? round[2] ? "Manage round" : "Your round" : section === "invitations" ? "Invitations" : section === "profile" ? "Account" : viewTitles[section],
    content: <Account section={section} joining={joining} creating={creating} roundId={round?.[1]} manage={!!round?.[2]} />,
  }
  return { title: "Page not found", content: <main id="main-content" tabIndex={-1} className="wrap account">
    <h1>Page not found</h1>
    <p>Check the round link with your organizer or <a href="/">return home</a>.</p>
  </main> }
}

const { title, content } = page()
document.title = title + " · Slot Exchange"
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    {!privatePage && <Header />}
    {content}
  </QueryClientProvider>
)
