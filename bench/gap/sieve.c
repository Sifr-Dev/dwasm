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
static i32 flags[1000000];
void _start(void) {
    u32 total = 0;
    for (i32 r = 0; r < 10; r++) {
        for (i32 i = 0; i < 1000000; i++) flags[i] = 1;
        for (i32 i = 2; i * i < 1000000; i++) if (flags[i] == 1) for (i32 j = i * i; j < 1000000; j += i) flags[j] = 0;
        for (i32 i = 2; i < 1000000; i++) total += (u32)flags[i];
    }
    print((i32)total);
}
