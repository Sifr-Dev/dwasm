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
static i32 ma[10000], mb[10000], mc[10000];
void _start(void) {
    for (i32 i = 0; i < 10000; i++) { ma[i] = i % 7; mb[i] = i % 5; }
    u32 sum = 0;
    for (i32 r = 0; r < 3; r++) {
        for (i32 i = 0; i < 100; i++) for (i32 j = 0; j < 100; j++) { u32 acc = 0; for (i32 k = 0; k < 100; k++) acc += (u32)ma[i * 100 + k] * (u32)mb[k * 100 + j]; mc[i * 100 + j] = (i32)acc; }
        for (i32 i = 0; i < 10000; i++) sum += (u32)mc[i];
    }
    print((i32)sum);
}
