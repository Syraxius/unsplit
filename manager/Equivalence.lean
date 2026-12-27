import Std

/- Conditional result for the Mint verifier. Each observation is an input.
   This model does not assume that every observation will be available. -/
namespace Unsplit.Equivalence

inductive Rule where
  | same | expected
  deriving Repr, DecidableEq

inductive Observation where
  | same | expected | changed | missing
  deriving Repr, DecidableEq

inductive Verdict where
  | pass | incomplete | review
  deriving Repr, DecidableEq

def policy : List (String × Rule) :=
  ["contents", "metadata", "links", "kernel", "packages", "configuration",
   "running_kernel", "pci", "usb", "services", "clock", "storage", "containers"].map
    (fun name => (name, Rule.same)) ++
  [("handoff", Rule.expected), ("protections", Rule.expected)]

def accepts : Rule → Observation → Prop
  | .same, .same | .expected, .expected => True
  | _, _ => False

def advance : Verdict → Rule → Observation → Verdict
  | .review, _, _ => .review
  | _, _, .missing => .incomplete
  | v, .same, .same | v, .expected, .expected => v
  | _, _, _ => .review

theorem step_pass (v r o) :
    advance v r o = .pass ↔ v = .pass ∧ accepts r o := by
  cases v <;> cases r <;> cases o <;> simp [advance, accepts]

theorem review_sticks (r o) : advance .review r o = .review := by
  cases r <;> cases o <;> rfl

def evaluate : List Rule → List Observation → Verdict → Verdict
  | [], [], v => v
  | r :: rs, o :: os, v => evaluate rs os (advance v r o)
  | _, _, _ => .review

-- The length check is part of the claim. Missing rows cannot disappear via zip.
def conforms : List Rule → List Observation → Prop
  | [], [] => True
  | r :: rs, o :: os => accepts r o ∧ conforms rs os
  | _, _ => False

theorem pass_exact (rs os v) :
    evaluate rs os v = .pass ↔ v = .pass ∧ conforms rs os := by
  induction rs generalizing os v with
  | nil => cases os <;> simp [evaluate, conforms]
  | cons r rs ih =>
    cases os with
    | nil => simp [evaluate, conforms]
    | cons o os => simp [evaluate, conforms, ih, step_pass, and_assoc]

theorem complete (rs os) (h : evaluate rs os .pass = .pass) :
    rs.length = os.length := by
  have ok := ((pass_exact rs os .pass).mp h).2
  clear h
  induction rs generalizing os with
  | nil => cases os <;> simp_all [conforms]
  | cons r rs ih =>
    cases os with
    | nil => simp [conforms] at ok
    | cons o os =>
      simp only [conforms] at ok
      simp [ih os ok.2]

-- Every protected observation is equal, for any representation of the
-- data. In the implementation these may be digests rather than raw files.
def observe {α : Type} [DecidableEq α] (a b : α) : Observation :=
  if a = b then .same else .changed

theorem equality_required {α : Type} [DecidableEq α] (a b : α) (rs os v)
    (h : evaluate (.same :: rs) (observe a b :: os) v = .pass) : a = b := by
  have ok := ((pass_exact _ _ _).mp h).2
  by_cases eq : a = b
  · exact eq
  · simp [conforms, observe, eq, accepts] at ok

-- A deterministic consumer of a list of protected observations sees
-- the same result. This excludes inputs such as scheduling or firmware
-- state that the caller did not measure. Refuse truncated lists.
def checks {α : Type} [DecidableEq α] : List α → List α → List Observation
  | [], [] => []
  | x :: xs, y :: ys => observe x y :: checks xs ys
  | _, _ => [.changed]

theorem equal_inputs {α : Type} [DecidableEq α] (xs ys : List α)
    (h : evaluate (xs.map (fun _ => .same)) (checks xs ys) .pass = .pass) :
    xs = ys := by
  induction xs generalizing ys with
  | nil => cases ys <;> simp_all [checks, evaluate]
  | cons a xs ih =>
    cases ys with
    | nil =>
      have ok := ((pass_exact _ _ _).mp h).2
      simp [checks, conforms, accepts] at ok
    | cons b ys =>
      simp only [List.map, checks] at h
      have eq := equality_required a b _ _ _ h
      subst b
      simp [observe, evaluate, advance] at h
      exact congrArg (List.cons a) (ih ys h)

theorem same_result {α β : Type} [DecidableEq α] (f : List α → β) (xs ys : List α)
    (h : evaluate (xs.map (fun _ => .same)) (checks xs ys) .pass = .pass) :
    f xs = f ys := congrArg f (equal_inputs xs ys h)

def ruleName : Rule → String
  | .same => "same"
  | .expected => "expected"

def obsName : Observation → String
  | .same => "same"
  | .expected => "expected"
  | .changed => "changed"
  | .missing => "missing"

def verdictName : Verdict → String
  | .pass => "PASS"
  | .incomplete => "INCOMPLETE"
  | .review => "REVIEW REQUIRED"

end Unsplit.Equivalence

open Unsplit.Equivalence

def main : IO Unit := do
  for (key, rule) in policy do
    IO.println s!"field|{key}|{ruleName rule}"
  for v in [Verdict.pass, .incomplete, .review] do
    for r in [Rule.same, .expected] do
      for o in [Observation.same, .expected, .changed, .missing] do
        IO.println s!"step|{verdictName v}|{ruleName r}|{obsName o}|{verdictName (advance v r o)}"
