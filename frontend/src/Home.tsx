import { useState } from "react"

const students = ["Rahul", "Aman", "Priya"]
const times = ["09:00", "09:30", "10:00"]
// Rahul wants Aman's time, Aman wants Priya's, and Priya wants Rahul's.
const agreed = [2, 0, 1]
const unchanged = [0, 1, 2]

function Schedule({ order, title }: { order: number[]; title: string }) {
  return <div className="roster">
    <h3>{title}</h3>
    <ol>{order.map((student, i) =>
      <li key={times[i]}>
        <time>{times[i]}</time>
        <span className={`student person-${student}`}>{students[student]}</span>
      </li>
    )}</ol>
  </div>
}

function Rotation() {
  const [accepted, setAccepted] = useState(true)
  const result = accepted ? agreed : unchanged
  return <section className="rotation" aria-label="Three-person example">
    <div className="scenario">
      <h2>Three-way swap</h2>
      <div role="group" aria-label="Example outcome">
        <button aria-pressed={accepted} onClick={() => setAccepted(true)}>All agree</button>
        <button aria-pressed={!accepted} onClick={() => setAccepted(false)}>One declines</button>
      </div>
    </div>
    <div className="timetable">
      <Schedule order={unchanged} title="Original" />
      <svg viewBox="0 0 140 216" preserveAspectRatio="none" aria-hidden="true">
        {unchanged.map(i => {
          const y = 36 + 72 * i
          const end = 36 + 72 * result.indexOf(i)
          return <g key={i} className={`person-${i}`}>
            <path d={`M0 ${y} C68 ${y} 72 ${end} 140 ${end}`} stroke="#152c52" strokeWidth="10" />
            <path d={`M0 ${y} C68 ${y} 72 ${end} 140 ${end}`} stroke="currentColor" strokeWidth="3" />
          </g>
        })}
      </svg>
      <Schedule order={result} title="Final" />
    </div>
    <p role="status">{accepted
      ? "Rahul moves to 09:30, Aman to 10:00 and Priya to 09:00."
      : "Priya declines. All three keep their original times."}</p>
  </section>
}

export function Home({ demoOnly = false }: { demoOnly?: boolean } = {}) {
  return <main id="main-content" tabIndex={-1} className="wrap home">
    <div className="intro">
      <div className="pitch">
        <h1>Need a different<br />time slot?</h1>
        <p>Choose times that fit your schedule for a lab, viva, interview or presentation. Your original slot stays yours until everyone agrees to the swap.</p>
        <div className="demo-paths">
          <a className="primary" href="/demo/participant">Try as a student
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M3 12h17m-7-7 7 7-7 7" />
            </svg>
          </a>
          <a className="organizer-demo" href="/demo">Try as an organizer</a>
        </div>
        <small>Both demos use sample schedules. No sign-in required.</small>
        {!demoOnly && <a className="existing-round" href="/account">Already assigned a slot? View my rounds →</a>}
      </div>
      <Rotation />
    </div>
    <section id="how" aria-labelledby="steps">
      <h2 id="steps">How it works</h2>
      <ol>
        <li><h3>Choose your times</h3><p>Open your organizer’s link and mark every time you’d accept. Only you can edit your choices.</p></li>
        <li><h3>Review your offer</h3><p>After requests close, your organizer publishes the plan. If you have a match, you’ll see your proposed time.</p></li>
        <li><h3>Confirm together</h3><p>Your time changes only when everyone in your swap accepts before the deadline. Otherwise, you keep your slot.</p></li>
      </ol>
    </section>
  </main>
}
