//! Bounded checks against the public Rust API, without a device or allocator.
//! See docs/verification.md for assumptions, tools and unverified cases.
#![no_std]

// Keep the proof domain fixed even if a future implementation changes its clock.
const _: () = assert!(weftlark::MAX_TIME == (1_u64 << 63) - 1);

#[cfg(kani)]
mod proofs;
