import Std

/- Model of the selection record, assuming isolated working files and
   an atomic pointer replacement. Disk flushes, validation and isolation
   are hypotheses, not consequences of this model. -/
namespace Unsplit.Checkpoint

structure Record where
  active : Nat
  previous : Option Nat
  serial : Nat
  deriving DecidableEq

def valid (good : Nat → Prop) (r : Record) : Prop :=
  good r.active ∧ ∀ p, r.previous = some p → good p

inductive Step (good : Nat → Prop) : Record → Record → Prop where
  | interrupted (r) : Step good r r
  | publish (r n) (checked : good n) :
      Step good r ⟨n, some r.active, r.serial + 1⟩
  | rollback (r n) (present : r.previous = some n) (checked : good n) :
      Step good r ⟨n, some r.active, r.serial + 1⟩

variable {good : Nat → Prop} {a b c : Record}

theorem preserved (h : valid good a) (step : Step good a b) : valid good b := by
  cases step with
  | interrupted => exact h
  | publish n checked | rollback n _ checked =>
    exact ⟨checked, by simpa using h.1⟩

theorem change_keeps_old (step : Step good a b) (changed : b ≠ a) :
    b.previous = some a.active ∧ b.serial = a.serial + 1 := by
  cases step with
  | interrupted => exact (changed rfl).elim
  | publish | rollback => exact ⟨rfl, rfl⟩

inductive Run (good : Nat → Prop) : Record → Record → Prop where
  | nil (r) : Run good r r
  | more {a b c : Record} : Run good a b → Step good b c → Run good a c

theorem any_prefix (h : valid good a) (run : Run good a b) : valid good b := by
  induction run with
  | nil => exact h
  | more _ step ih => exact preserved ih step

end Unsplit.Checkpoint
