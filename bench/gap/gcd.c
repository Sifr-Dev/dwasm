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
static i32 gcd(i32 a, i32 b) { if (b == 0) return a; return gcd(b, a % b); }
void _start(void) {
    u32 s = 0;
    for (i32 i = 1; i <= 2000; i++) for (i32 j = 1; j <= 2000; j++) s += (u32)gcd(i, j);
    print((i32)s);
}
