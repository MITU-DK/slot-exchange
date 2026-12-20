import { createRoot } from "react-dom/client"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { Home } from "./Home"
import { Demo } from "./Demo"
import { ParticipantDemo } from "./ParticipantDemo"
import { Header } from "./Header"
import "./style.css"
import "./home.css"
import "./account.css"

const path = location.pathname.replace(/\/+$/, "") || "/"
const student = path === "/demo/participant"
const organizer = path === "/demo"
document.title = (student ? "Student" : organizer ? "Organizer" : "Campus") + " demo · Slot Exchange"
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={new QueryClient()}>
    <Header><nav aria-label="Demo"><a href={student ? "/demo" : "/demo/participant"}>
      {student ? "Organizer demo" : "Student demo"}
    </a></nav></Header>
    {student ? <ParticipantDemo /> : organizer ? <Demo /> : <Home demoOnly />}
  </QueryClientProvider>
)
