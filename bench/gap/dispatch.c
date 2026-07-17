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
static i32 n = 100000;
static i32 ops[100000];
void _start(void) {
    u32 acc = 0;
    for (i32 i = 0; i < n; i++) ops[i] = i % 8;
    for (i32 r = 0; r < 20; r++) {
        for (i32 i = 0; i < n; i++) {
            switch (ops[i]) {
                case 0: acc += 1; break;
                case 1: acc += 2; break;
                case 2: acc += 3; break;
                case 3: acc += 4; break;
                case 4: acc += 5; break;
                case 5: acc += 6; break;
                case 6: acc += 7; break;
                case 7: acc += 8; break;
                default: acc -= 1; break;
            }
        }
    }
    print((i32)acc);
}
