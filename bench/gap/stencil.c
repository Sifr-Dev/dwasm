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
static double a[1000000];
static double b[1000000];
void _start(void) {
    for (i32 i = 0; i < 1000000; i++) a[i] = (double)i * 0.5;
    for (i32 r = 0; r < 10; r++)
        for (i32 i = 1; i < 999999; i++) b[i] = a[i - 1] + a[i] * 2.0 + a[i + 1];
    double t = 0.0;
    for (i32 i = 0; i < 1000000; i++) t += b[i];
    print((i64)(t / 1000.0));
}
