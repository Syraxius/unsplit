import Std

/- Arithmetic and phase model for a *single* active installation.
The OS and TPM supply the predicates. This does not prove their correctness,
persistent ordering, exclusivity of physical writes or the shell implementation. -/
namespace Unsplit.Handoff

inductive Phase where
  | locked | early | mapped | closed
  deriving DecidableEq

structure State where
  phase : Phase
  trusted : Bool
  clean : Bool

def release (s : State) : Prop := s.phase = .early ∧ s.trusted = true

inductive Transition : State → State → Prop where
  | measure (trusted clean : Bool) :
      Transition ⟨.locked, false, clean⟩ ⟨.early, trusted, clean⟩
  | openVolume (s : State) (ok : release s) (clean : s.clean = true) :
      Transition s ⟨.mapped, s.trusted, s.clean⟩
  | close (s : State) : Transition s ⟨.closed, false, s.clean⟩

theorem authorized_write {s t : State} (step : Transition s t) (write : t.phase = .mapped) :
    release s ∧ s.clean = true := by
  cases step with
  | openVolume _ ok clean => exact ⟨ok, clean⟩
  | measure | close => contradiction

theorem no_late_release {s : State} (late : s.phase = .mapped ∨ s.phase = .closed) :
    ¬ release s := by
  intro h
  rcases late with h' | h' <;> simp [h.1] at h'

-- All counts are KiB. A safe bound on metadata amplification and other
-- concurrent use is an assumption that must be independently qualified.
def admitted (inner outer margin : Nat) : Nat := min inner (outer - margin)

theorem never_overcommit {inner outer margin spent extra : Nat}
    (room : margin ≤ outer) (limit : spent ≤ admitted inner outer margin)
    (overhead : extra ≤ margin) : spent + extra ≤ outer := by
  unfold admitted at limit
  omega

theorem recompute_after_switch {a b outer margin used released : Nat}
    (room : margin ≤ outer)
    (first : used ≤ admitted a outer margin) :
    used + admitted b (outer - used + released) margin + margin ≤ outer + released := by
  unfold admitted at *
  omega

theorem measured_headroom {inner outer spent extra : Nat}
    (gap : inner + 262144 ≤ outer + 8192)
    (limited : spent ≤ inner) (overhead : extra ≤ 8192) :
    spent + extra + 245760 ≤ outer := by omega
end Unsplit.Handoff
