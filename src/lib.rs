//! Weftlark execution framework for protocol 0.2.
//!
//! [`Resource`] serializes a platform's ordinary writes. A [`LocalSkill`] only
//! proposes actions. The trusted adapter must deliver [`Event::Commit`] with
//! a fresh execution timestamp and drive [`Resource::tick`] even during silence.
//! [`Registry`] shares attention between resources on the same clock.
//! [`routine::Machine`] selects and composes local primitives using a bounded
//! rule table. It requires separate dispatch and effect reports to advance.
//! [`recovery::Task`] preserves the mission while reviewing further attempts.
//! [`Scope`] checks the optional world, run and channel binding before delivery.
//! [`Endpoint`] also enforces an immutable Lock 1 installation at ingress.
//! [`usage::Attempt`] and [`usage::Continuity`] can veto a stale first use
//! or a gap in independently observed authority. Neither grants a write.
//! [`usage::GuardedAttempt`] also checks the observation history and the
//! protection up to the irreversible point for every installed Use 2 guard.
//!
//! [`device::Ledger`] binds a serial device call to its original SDK
//! callback across timeouts and replacement. It never supplies a grant.
//!
//! The default uses caller-sized [`Inline`] buffers and no allocator. The
//! optional `alloc` feature adds shared vectors and a growable registry.
//! Neither configuration supplies I/O, background tasks or device drivers.
//! Callback costs, authentication, clock conversion, device aliases and the
//! physical response to a barrier belong to the integration.
#![no_std]
#![forbid(unsafe_code)]

#[cfg(feature = "alloc")]
extern crate alloc;
mod storage;
pub use storage::*;
mod types;
pub use types::*;
mod runtime;
pub use runtime::*;
mod registry;
pub use registry::*;
pub mod achievement;
pub mod capability;
pub mod coverage;
pub mod device;
pub mod inquiry;
pub mod recovery;
pub mod rehearsal;
pub mod residual;
pub mod routine;
pub mod sampling;
mod scope;
pub mod self_model;
pub mod sensor_view;
pub mod transition;
pub mod usage;
pub mod visibility;
pub use scope::*;
mod binding;
pub use binding::*;

/// Supported base profile. The independent conformance tests check the pin.
pub const PROTOCOL_VERSION: &str = "0.2";

fn require(test: bool, err: Error) -> Check {
    if test { Ok(()) } else { Err(err) }
}
