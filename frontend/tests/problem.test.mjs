import assert from "node:assert/strict"
import test from "node:test"
import { describeProblem } from "../src/problem.ts"

const fallback = "Request failed. Try again."

test("a plain server message is shown as written", () => {
  assert.equal(describeProblem("Choose a future request cutoff"), "Choose a future request cutoff")
})

test("a roster rule broken in one row names that row without the framework prefix", () => {
  const detail = [{ type: "value_error", loc: ["body"], msg: "Value error, Row 3: owner IDs that differ only by letter case are ambiguous" }]
  assert.equal(describeProblem(detail), "Row 3: owner IDs that differ only by letter case are ambiguous")
})

test("a field error names the row and field", () => {
  const detail = [{ type: "string_too_long", loc: ["body", "assignments", 1, "owner"], msg: "String should have at most 200 characters" }]
  assert.equal(describeProblem(detail), "Row 2, owner: String should have at most 200 characters")
})

test("a top-level field error names the field and long lists are shortened", () => {
  const issue = n => ({ type: "x", loc: ["body", "title"], msg: `Problem ${n}` })
  assert.equal(describeProblem([issue(1)]), "title: Problem 1")
  assert.equal(describeProblem([issue(1), issue(2), issue(3), issue(4), issue(5)]),
    "title: Problem 1; title: Problem 2; title: Problem 3 (and 2 more)")
})

test("anything unrecognised falls back to the generic message", () => {
  for (const detail of [undefined, null, 5, {}, [], [{}], [{ loc: ["body"] }]]) assert.equal(describeProblem(detail), fallback)
})
