// Input bounds validated in extract.py. All disjoint buffers are owned by the caller.
using i32 = __INT32_TYPE__;
using usize = __SIZE_TYPE__;

extern "C" i32 rail_tick(i32 cmd, i32 enc, i32 slow, i32 trigger) noexcept {
    const auto gap = cmd - enc;
    if (gap > 9500 || gap < -9500) return -1;
    const i32 state = gap >= trigger ? 1 : slow;
    const i32 rate = state == 1 ? 700 : 1600;
    const i32 left = 120000 - cmd;
    auto ramp = left / 8;
    if (ramp < 100) ramp = 100;
    if (ramp > rate) ramp = rate;
    if (ramp > left) ramp = left;
    return (cmd + ramp) * 2 + state;
}

extern "C" i32 rail_run(const i32* src, usize n, i32* dst, usize m, i32 trigger) noexcept {
    if (m != n) return -2;
    i32 y = 0, count = 0;
    for (usize i = 0; i < n; ++i) {
        const auto x = src[i];
        if (x == -1000000) {
            y = 0;
        } else {
            y = rail_tick(y / 2, x, y % 2, trigger);
            count += (y == -1);
        }
        dst[i] = y;
    }
    return count;
}
