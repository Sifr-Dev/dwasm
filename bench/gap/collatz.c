typedef unsigned int u32; typedef int i32; typedef long long i64; typedef unsigned long long u64;
__attribute__((import_module("wasi_snapshot_preview1"), import_name("fd_write"))) i32 fd_write(i32, const void *, i32, i32 *);
static void print(i64 v) {
    char buf[24]; int p = 24; u64 u = v < 0 ? 0 - (u64)v : (u64)v;
    buf[--p] = '\n';
    do { buf[--p] = '0' + (int)(u % 10); u /= 10; } while (u);
    if (v < 0) buf[--p] = '-';
    struct { const void *b; i32 n; } io = { buf + p, 24 - p }; i32 w;
    fd_write(1, &io, 1, &w);
}
static i32 steps(i64 n) { i32 c = 0; while (n != 1) { if (n % 2 == 0) n = n / 2; else n = 3 * n + 1; c++; } return c; }
void _start(void) {
    i64 total = 0; i32 best = 0;
    for (i64 i = 1; i <= 400000; i++) { i32 s = steps(i); total += s; if (s > best) best = s; }
    print(total); print(best);
}
