import Std.Tactic.BVDecide

/-
  A model of the constant folder of dwc (cf in compiler/src/05_emit.dw, fold in reference/dwasm/codegen.py).
  Checked with Lean 4.15.0, core only, no Mathlib.

  What is proved here:
    1. fold_sound: if the model of the folder answers some v for an expression, the WebAssembly semantics of the
       expression (division and remainder trap on zero, signed division traps on min / -1) gives some v as well, so a fold never
       removes a trap and never changes a value.
    2. wrap32, add64, sub64, mul64: the D compiler computes an i32 operation in i64 and wraps the result with i64(i32(v)).
       These lemmas show that this equals the 32-bit operation, for every input.
  What is not proved: that the D or Python source implements this model (the model is a hand translation, and the check
  that the programs agree with each other and with the unfolded form is verify/fold.py, a test), the parser, the type
  checker, and the byte layout of the emitted constant.
-/

namespace DFold

inductive Op | add | sub | mul | div | rem | eq | ne | lt | gt | le | ge
  deriving DecidableEq

inductive E (w : Nat) where
  | lit : BitVec w → E w
  | neg : E w → E w
  | not : E w → E w
  | bin : Op → E w → E w → E w

def b2v {w : Nat} (b : Bool) : BitVec w := if b then 1#w else 0#w

/-- Operator semantics as WebAssembly defines them: none is a trap. -/
def wasmOp {w : Nat} : Op → BitVec w → BitVec w → Option (BitVec w)
  | .add, a, b => some (a + b)
  | .sub, a, b => some (a - b)
  | .mul, a, b => some (a * b)
  | .div, a, b => if b = 0#w then none else if b = -1#w ∧ a = BitVec.intMin w then none else some (a.sdiv b)
  | .rem, a, b => if b = 0#w then none else some (a.srem b)
  | .eq, a, b => some (b2v (a == b))
  | .ne, a, b => some (b2v (a != b))
  | .lt, a, b => some (b2v (a.slt b))
  | .gt, a, b => some (b2v (b.slt a))
  | .le, a, b => some (b2v (a.sle b))
  | .ge, a, b => some (b2v (b.sle a))

/-- The folder: the same, except that a remainder of min by -1 is also left alone. -/
def foldOp {w : Nat} : Op → BitVec w → BitVec w → Option (BitVec w)
  | .rem, a, b => if b = 0#w then none else if b = -1#w ∧ a = BitVec.intMin w then none else some (a.srem b)
  | o, a, b => wasmOp o a b

def eval {w : Nat} : E w → Option (BitVec w)
  | .lit v => some v
  | .neg e => (eval e).map (fun v => 0#w - v)
  | .not e => (eval e).map (fun v => b2v (v == 0#w))
  | .bin o l r => do let a ← eval l; let b ← eval r; wasmOp o a b

def fold {w : Nat} : E w → Option (BitVec w)
  | .lit v => some v
  | .neg e => (fold e).map (fun v => 0#w - v)
  | .not e => (fold e).map (fun v => b2v (v == 0#w))
  | .bin o l r => do let a ← fold l; let b ← fold r; foldOp o a b

theorem foldOp_sound {w : Nat} (o : Op) (a b v : BitVec w) (h : foldOp o a b = some v) : wasmOp o a b = some v := by
  cases o <;> simp only [foldOp, wasmOp] at h ⊢ <;> first | exact h | skip
  split at h <;> simp_all

theorem fold_sound {w : Nat} (e : E w) (v : BitVec w) (h : fold e = some v) : eval e = some v := by
  induction e generalizing v with
  | lit x => simpa [fold, eval] using h
  | neg e ih =>
    simp only [fold, Option.map_eq_some'] at h
    obtain ⟨x, hx, rfl⟩ := h
    simp [eval, ih x hx]
  | not e ih =>
    simp only [fold, Option.map_eq_some'] at h
    obtain ⟨x, hx, rfl⟩ := h
    simp [eval, ih x hx]
  | bin o l r ihl ihr =>
    cases hl : fold l with
    | none => simp [fold, hl] at h
    | some a =>
      cases hr : fold r with
      | none => simp [fold, hl, hr] at h
      | some b =>
        simp only [fold, hl, hr, Option.bind_eq_bind, Option.some_bind] at h
        simp only [eval, ihl a hl, ihr b hr, Option.bind_eq_bind, Option.some_bind]
        exact foldOp_sound o a b v h

/-- The folder never answers where WebAssembly traps. -/
theorem fold_no_trap {w : Nat} (e : E w) (v : BitVec w) (h : fold e = some v) : (eval e).isSome := by
  rw [fold_sound e v h]; rfl

/-! The D compiler works in i64 and wraps to the node type with i64(i32(v)). -/

def wrap32 (x : BitVec 64) : BitVec 32 := x.truncate 32

theorem add64 (a b : BitVec 32) : wrap32 (a.signExtend 64 + b.signExtend 64) = a + b := by
  unfold wrap32; bv_decide
theorem sub64 (a b : BitVec 32) : wrap32 (a.signExtend 64 - b.signExtend 64) = a - b := by
  unfold wrap32; bv_decide
theorem mul64 (a b : BitVec 32) : wrap32 (a.signExtend 64 * b.signExtend 64) = a * b := by
  unfold wrap32; bv_decide
theorem neg64 (a : BitVec 32) : wrap32 (0#64 - a.signExtend 64) = 0#32 - a := by
  unfold wrap32; bv_decide

end DFold
