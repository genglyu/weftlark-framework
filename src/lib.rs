//! Weftlark execution framework for protocol 0.1.
//!
//! [`Resource`] serializes a platform's ordinary writes. A [`LocalSkill`] only
//! proposes actions. The trusted adapter must deliver [`Event::Commit`] with
//! a fresh execution timestamp and drive [`Resource::tick`] even during silence.
//! [`Registry`] shares attention between resources on the same clock.
//! [`Scope`] checks the optional world, run and channel binding before delivery.
//! [`Endpoint`] also enforces an immutable Lock 1 installation at ingress.
//!
//! This crate has no allocator, I/O, background tasks or built-in device drivers.
//! Callback costs, authentication, clock conversion, device aliases and the
//! physical response to a barrier belong to the integration.
#![no_std]
#![forbid(unsafe_code)]

mod types;
pub use types::*;
mod runtime;
pub use runtime::*;
mod registry;
pub use registry::*;
mod scope;
pub use scope::*;
mod binding;
pub use binding::*;

/// Supported base profile. The independent conformance tests check the pin.
pub const PROTOCOL_VERSION: &str = "0.1";

fn require(test: bool, err: Error) -> Check {
    if test { Ok(()) } else { Err(err) }
}
