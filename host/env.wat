;; Test host for `import fn`. Module name "env". Every function is pure except through $n, the counter.
;; docs/SPEC.md "Imports" lists the same semantics; reference/dwasm/interp.py implements them in Python.
(module
  (global $n (mut i32) (i32.const 0))
  (func (export "inc") (param i32) (result i32) local.get 0 i32.const 1 i32.add)
  (func (export "mul64") (param i64 i64) (result i64) local.get 0 local.get 1 i64.mul)
  (func (export "half") (param f64) (result f64) local.get 0 f64.const 0.5 f64.mul)
  (func (export "mix") (param i32 i64 f64) (result f64)
    local.get 0 f64.convert_i32_s local.get 1 f64.convert_i64_s f64.add local.get 2 f64.add)
  (func (export "tick") (result i32)
    global.get $n i32.const 1 i32.add global.set $n global.get $n)
  (func (export "bump") (param i32)
    global.get $n local.get 0 i32.add global.set $n)
)
