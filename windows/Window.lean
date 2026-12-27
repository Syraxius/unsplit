import Std

/- Arithmetic specification for us_map on the QEMU fixture, in sectors.
   This does not model the WDM callbacks, SCSI buffers or C compiler. -/
namespace Unsplit

def guardSize : Nat := 32768
def visible : Nat := 167772160
def backing : Nat := visible + 2 * guardSize

def translate (lba count : Nat) : Option Nat :=
  if lba ≥ visible ∨ count > visible - lba then none
  else some (lba + guardSize)

theorem accepted {lba count p : Nat} :
    translate lba count = some p ↔
      lba < visible ∧ lba + count ≤ visible ∧ p = lba + guardSize := by
  unfold translate
  split <;> simp <;> omega

-- The end is exclusive. A zero-length transfer also needs a valid start.
theorem inside {lba count p : Nat} (ok : translate lba count = some p) :
    guardSize ≤ p ∧ p < backing - guardSize ∧ p + count ≤ backing - guardSize := by
  obtain ⟨h₁, h₂, h₃⟩ := accepted.mp ok
  unfold backing
  omega

theorem fits_read10 {lba count p : Nat} (ok : translate lba count = some p) :
    p < 2^32 := by
  have h := (inside ok).2.1
  unfold backing visible guardSize at h
  omega

theorem restore {lba count p : Nat} (ok : translate lba count = some p) :
    p - guardSize = lba := by
  rw [(accepted.mp ok).2.2]
  omega

theorem disjoint {a b n m p q : Nat} (left : translate a n = some p)
    (right : translate b m = some q) (order : a + n ≤ b) : p + n ≤ q := by
  rw [(accepted.mp left).2.2, (accepted.mp right).2.2]
  omega

end Unsplit
