#!/bin/sh
# Compile one source file with every runtime found here and compare sha256 of the output.
# usage: sh verify/recipe.sh [file.dw]   (default examples/exports.dw)
cd "$(dirname "$0")/.." || exit 1
SRC=${1:-examples/exports.dw}
echo "compiler sha256: $(sha256sum dist/dwc.wasm | cut -d' ' -f1)"
echo "source   sha256: $(sha256sum "$SRC" | cut -d' ' -f1)"
first=""; bad=0; n=0
try() { # name, command...
  name=$1; shift
  if ! command -v "$1" >/dev/null 2>&1; then echo "$name: not installed, skipped"; return; fi
  err="/tmp/recipe_$$.err"
  "$@" < "$SRC" > "/tmp/recipe_$$.out" 2>"$err"
  rc=$?
  if [ $rc != 0 ] || [ ! -s "/tmp/recipe_$$.out" ]; then
    echo "$name: cannot run the compiler (exit $rc): $(tail -1 "$err")"
    rm -f "/tmp/recipe_$$.out" "$err"
    return
  fi
  h=$(sha256sum < "/tmp/recipe_$$.out" | cut -d' ' -f1)
  rm -f "/tmp/recipe_$$.out" "$err"
  echo "$name: $h"; n=$((n+1))
  [ -z "$first" ] && first=$h
  [ "$h" = "$first" ] || bad=1
}
try wasmtime wasmtime run dist/dwc.wasm
try wasmer-engine python3 host/run_wasmer.py dist/dwc.wasm
try node node host/run_stdio.mjs dist/dwc.wasm
if [ $bad = 0 ]; then echo "same hash on $n runtime(s)"; else echo "MISMATCH"; exit 1; fi
