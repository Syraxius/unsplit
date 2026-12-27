import Std

/- Arithmetic model of the Linux handoff, in KiB. All measurements and the
   bound on extra writes are hypotheses. This does not verify either filesystem. -/
namespace Unsplit

def reserve (inner outer margin : Nat) : Nat := inner + margin - outer

theorem target {inner outer margin : Nat}
    (room : margin ≤ outer) (capacity : outer ≤ inner + margin) :
    inner - reserve inner outer margin = outer - margin := by
  unfold reserve
  omega

-- Changes to the NTFS count are passed through one-for-one if neither
-- measurement is limited by the size of the inner disk.
theorem reclaim {inner outer margin freed : Nat}
    (room : margin ≤ outer) (capacity : outer + freed ≤ inner + margin) :
    inner - reserve inner (outer + freed) margin =
      inner - reserve inner outer margin + freed := by
  unfold reserve
  omega

-- The guest remeasures after reservation. If total uncharged writes are
-- bounded, spending the full ext4 budget cannot overrun the outer volume.
theorem bounded_spend {inner outer margin spent overhead : Nat}
    (minimum : 32768 ≤ margin)
    (admitted : inner + margin ≤ outer + 8192)
    (limited : spent ≤ inner)
    (extra : overhead ≤ 8192) :
    spent + overhead + 16384 ≤ outer := by
  omega

end Unsplit
