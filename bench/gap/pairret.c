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
typedef struct { i32 q; i32 r; } QR;
static QR dm(i32 a) { QR v; v.q = a / 7; v.r = a % 7; return v; }
void _start(void) {
    u32 acc = 0;
    for (i32 i = 0; i < 100000; i++) {
        QR v = dm(i * 13 + 5);
        acc += v.q * 3 + v.r;
    }
    print((i32)acc);
}
