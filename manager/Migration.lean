import Std

/- Arithmetic on byte counts and GPT sectors, independent of any OS API.
   Assumes correct input measurements, reliable verification and atomic activation. -/
namespace Unsplit.Migration

def staging (used inodes : Nat) : Nat :=
  used + max 2147483648 (max ((used + 9) / 10) (inodes * 4096)) + 8589934592

def shortfall (needed free : Nat) : Nat := needed - free

theorem staging_margin (used inodes : Nat) :
    used + 10737418240 ≤ staging used inodes := by
  unfold staging
  omega

theorem exact_deficit (needed free : Nat) :
    shortfall needed free = 0 ↔ needed ≤ free := by
  unfold shortfall
  omega

-- The VM reserves 4 KiB extents. "old" is the existing allocated
-- reservation in KiB, excluded from "inner". Assume no other writer,
-- perfect accounting and successful fallocate or truncate, then remeasure.
def reserve (old inner outer : Nat) : Nat :=
  ((old + inner + 262144 - outer + 3) / 4) * 4

theorem rounded_budget (old inner outer : Nat) (room : 262144 ≤ outer) :
    let usable := old + inner - reserve old inner outer
    usable + 262144 ≤ outer ∧
    min (old + inner) (outer - 262144) ≤ usable + 3 := by
  unfold reserve
  omega

theorem no_excess_reservation (old inner outer : Nat)
    (room : old + inner + 262144 ≤ outer) : reserve old inner outer = 0 := by
  unfold reserve
  omega

-- Windows, recovery, Linux and the immutable OEM tail are consecutive.
def recoveryStart (start windows linux : Nat) := start + windows + linux

theorem preserve_tail (start windows recovery linux tail : Nat)
    (adjacent : start + windows + recovery + linux = tail) :
    recoveryStart start windows linux + recovery = tail := by
  unfold recoveryStart
  omega

inductive Phase where
  | original | copied | trial | accepted | reclaimed
  deriving DecidableEq

structure Evidence where
  verified : Bool
  booted : Bool
  backup : Bool
  recovery : Bool
  consent : Bool

inductive Step (e : Evidence) : Phase → Phase → Prop where
  | copy : Step e .original .copied
  | launch (ok : e.verified = true) : Step e .copied .trial
  | accept (success : e.booted = true) : Step e .trial .accepted
  | reclaim (verified : e.verified = true) (booted : e.booted = true)
      (backup : e.backup = true) (recovery : e.recovery = true)
      (consent : e.consent = true) : Step e .accepted .reclaimed
  | rollback (p : Phase) (available : p ≠ .reclaimed) : Step e p .original

theorem guarded_reclaim {e : Evidence} {p : Phase} (step : Step e p .reclaimed) :
    p = .accepted ∧ e.verified = true ∧ e.booted = true ∧ e.backup = true ∧
    e.recovery = true ∧ e.consent = true := by
  cases step with
  | reclaim verified booted backup recovery consent =>
    exact ⟨rfl, verified, booted, backup, recovery, consent⟩

-- The CLI is read-only outside a private lab. This model states the required
-- future behavior and does not grant permission to modify a physical disk.
end Unsplit.Migration

open Unsplit.Migration

def main : IO Unit := do
  for i in [:256] do
    let used := (i + 1) * 1073741823
    let inodes := 1 + (i * 52967) % 2400000
    let free := (i + 1) * 1234567891
    let old := 4 * ((i * 743713) % 10485760)
    let inner := 4 * ((i * 693763) % 10485760)
    let outer := 327681 + (i * 3165349 % 83000000)
    let target := 1024 * reserve old inner outer
    let budget := staging used inodes
    let start := recoveryStart 2048 (i+1) (i+3)
    IO.println s!"{used} {inodes} {free} {budget} {shortfall budget free} {start} {old * 1024} {inner} {outer} {target}"
