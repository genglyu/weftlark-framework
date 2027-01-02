//! Optional, allocation-free host checks. The caller owns the domain metric,
//! provenance records, clock and response. No check grants a write or an exit.
#![no_std]
#![forbid(unsafe_code)]

mod completion;
pub mod cross_review;
pub mod deliberation;
mod evidence;
pub mod evidence_window;
pub mod hypothesis;
pub mod model_revision;
mod progress;
pub mod reconsideration;

pub use completion::*;
pub use evidence::*;
pub use progress::*;
