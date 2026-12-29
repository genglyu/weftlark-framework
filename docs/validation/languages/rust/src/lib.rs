#![cfg_attr(target_arch = "wasm32", no_std)]

#[cfg(all(target_arch = "wasm32", not(test)))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    core::arch::wasm32::unreachable()
}

// Input bounds validated in extract.py.
#[unsafe(no_mangle)]
pub extern "C" fn rail_tick(cmd: i32, enc: i32, slow: i32, trigger: i32) -> i32 {
    let gap = cmd - enc;
    if !(-9500..=9500).contains(&gap) {
        return -1;
    }
    let state = if gap >= trigger { 1 } else { slow };
    let rate = if state == 1 { 700 } else { 1600 };
    let left = 120000 - cmd;
    let ramp = (left / 8).max(100).min(rate).min(left);
    (cmd + ramp) * 2 + state
}

fn run(src: &[i32], dst: &mut [i32], trigger: i32) -> i32 {
    let mut y = 0;
    let mut count = 0;
    for (&x, out) in src.iter().zip(dst) {
        if x == -1000000 {
            y = 0;
        } else {
            y = rail_tick(y / 2, x, y % 2, trigger);
            count += (y == -1) as i32;
        }
        *out = y;
    }
    count
}

/// # Safety
/// The caller provides non-null, aligned, disjoint slices with valid lifetimes.
/// Sensor values and trigger are bounded as in the archived rail trials.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rail_run(
    src: *const i32,
    n: usize,
    dst: *mut i32,
    m: usize,
    trigger: i32,
) -> i32 {
    if m != n {
        return -2;
    }
    let src = unsafe { core::slice::from_raw_parts(src, n) };
    let dst = unsafe { core::slice::from_raw_parts_mut(dst, m) };
    run(src, dst, trigger)
}

#[test]
fn boundaries() {
    assert_eq!(rail_tick(22400, 13821, 0, 8580), 48000);
    assert_eq!(rail_tick(22400, 13820, 0, 8580), 46201);
    assert_eq!(rail_tick(22400, 18000, 1, 8580), 46201);
    assert_eq!(rail_tick(22400, 12899, 0, 8580), -1);
    assert_eq!(rail_tick(119980, 119950, 1, 8580), 240001);
}
