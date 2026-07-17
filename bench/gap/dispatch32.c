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
    for (i32 i = 0; i < n; i++) ops[i] = (i * 7 + 3) % 32;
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
                case 8: acc += 9; break;
                case 9: acc += 10; break;
                case 10: acc += 11; break;
                case 11: acc += 12; break;
                case 12: acc += 13; break;
                case 13: acc += 14; break;
                case 14: acc += 15; break;
                case 15: acc += 16; break;
                case 16: acc += 17; break;
                case 17: acc += 18; break;
                case 18: acc += 19; break;
                case 19: acc += 20; break;
                case 20: acc += 21; break;
                case 21: acc += 22; break;
                case 22: acc += 23; break;
                case 23: acc += 24; break;
                case 24: acc += 25; break;
                case 25: acc += 26; break;
                case 26: acc += 27; break;
                case 27: acc += 28; break;
                case 28: acc += 29; break;
                case 29: acc += 30; break;
                case 30: acc += 31; break;
                case 31: acc += 32; break;
                default: acc -= 1; break;
            }
        }
    }
    print((i32)acc);
}
