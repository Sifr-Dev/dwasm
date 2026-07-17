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
void _start(void) {
    u32 s = 0;
    for (u32 r = 0; r < 3000000; r++) { u32 a = 0, b = 1; for (u32 i = 0; i < 40; i++) { u32 n = a + b; a = b; b = n; } s += a; }
    print((i32)s);
}
