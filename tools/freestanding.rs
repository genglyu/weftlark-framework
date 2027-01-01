//! Link core and example checks in a single freestanding test executable.
#![no_std]
#![cfg_attr(target_os = "none", no_main)]

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    core::arch::wasm32::unreachable()
}
#[cfg(target_os = "none")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // A probe that fails to return also fails the emulator's instruction bound.
    loop {
        core::hint::spin_loop();
    }
}

#[path = "../tests/common/mod.rs"]
mod common;
#[path = "../tests/probe.rs"]
mod core_probe;
#[path = "../examples/codex_lab/probe.rs"]
mod slide_probe;
#[path = "../tests/usage.rs"]
mod use_boundary;

// The standalone probe owns this single entry symbol. No unsafe calls in the library.
#[unsafe(no_mangle)]
pub extern "C" fn probe(mode: i32) -> i32 {
    if mode == 11 {
        use_boundary::boundary()
    } else if (8..=10).contains(&mode) {
        slide_probe::slide_memory(mode - 8)
    } else {
        core_probe::run(mode)
    }
}
