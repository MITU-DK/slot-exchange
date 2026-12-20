import { sectionName, type AcademicSection } from "./Sections"
export const activityTypes = {
  interview: "Interview",
  lab: "Lab batch",
  viva: "Viva",
  presentation: "Project presentation",
  mentorship: "Mentorship",
  workshop: "Workshop",
  office_hours: "Office hours",
}

export const objectives = {
  satisfaction: "Lowest total rank",
  fairness: "Best worst rank",
  participation: "Ignore rankings",
}

export type Objective = keyof typeof objectives

export const objectiveHelp = {
  satisfaction: "Prefer the lowest sum of choice ranks across all offers.",
  fairness: "Improve the worst choice rank first, then the next worst.",
  participation: "Treat all acceptable alternatives equally, even if students ranked them.",
}

export type RoundDetails = {
  objective?: Objective
  academic?: AcademicSection | null
  activity_type: keyof typeof activityTypes
  venue: string
  instructions: string
}

export function RoundContext({ details, compact = false }: { details: RoundDetails; compact?: boolean }) {
  return <div className="round-context">
    <p>{activityTypes[details.activity_type]}{details.venue && <> · {details.venue}</>}</p>
    {details.academic && <p>{sectionName(details.academic)}</p>}
    {!compact && details.objective && <p>Matching priority · {objectives[details.objective]}</p>}
    {!compact && details.instructions && <p className="round-instructions">{details.instructions}</p>}
  </div>
}
