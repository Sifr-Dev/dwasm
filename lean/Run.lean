/- Appended to Fold.lean by verify/leanfold.py. Reads one expression per line, in prefix form, and prints the value of the model's
   `fold` (as a signed integer) or `none`. Line: WIDTH TOKEN... with tokens  lit N | neg | not | bin OP  (OP is add sub mul div rem eq ne lt gt le ge). -/
open DFold

def opOf : String → Option Op
  | "add" => some .add | "sub" => some .sub | "mul" => some .mul | "div" => some .div | "rem" => some .rem
  | "eq" => some .eq | "ne" => some .ne | "lt" => some .lt | "gt" => some .gt | "le" => some .le | "ge" => some .ge
  | _ => none

def parseE (w : Nat) : Nat → List String → Option (E w × List String)
  | 0, _ => none
  | n+1, "lit" :: v :: rest => (v.toInt?).map fun i => (E.lit (BitVec.ofInt w i), rest)
  | n+1, "neg" :: rest => (parseE w n rest).map fun (e, r) => (E.neg e, r)
  | n+1, "not" :: rest => (parseE w n rest).map fun (e, r) => (E.not e, r)
  | n+1, "bin" :: o :: rest => do
      let op ← opOf o
      let (l, r1) ← parseE w n rest
      let (r, r2) ← parseE w n r1
      pure (E.bin op l r, r2)
  | _, _ => none

def line (s : String) : String :=
  match s.splitOn " " |>.filter (· ≠ "") with
  | ws :: toks =>
    match ws.toNat? with
    | none => "bad"
    | some w =>
      match parseE w 200 toks with
      | some (e, []) => match fold e with | some v => toString v.toInt | none => "none"
      | _ => "bad"
  | [] => "bad"

partial def loop (h : IO.FS.Stream) : IO Unit := do
  let l ← h.getLine
  if l.isEmpty then return
  IO.println (line l.trimRight)
  loop h

def main : IO Unit := do loop (← IO.getStdin)
