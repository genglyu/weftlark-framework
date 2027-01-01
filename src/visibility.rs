//! Read-only assistance to restore the requester's own view. The caller
//! authenticates evidence, serializes the route ledger and persists outstanding
//! claims. None of these checks issue an order or withdraw a physical barrier.

use crate::{Digest, Grade};

pub mod body;

/// An observation checked for one purpose cannot answer a different question.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Purpose {
    /// An observer matching its own position to a static map.
    StaticMatch,
    /// Unfiltered input to a separate hazard review, including stale data.
    HazardInput,
    /// A finding that a passage is clear.
    Clearance,
    /// The requester's own position.
    ReceiverPose,
}

/// Restricted uses of an original acquisition or a derived matching copy.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct DataUse {
    derived: bool,
    matched: Grade,
}

impl DataUse {
    /// Restore trusted provenance. A copy counts as derived even if no
    /// samples were removed. Never infer this flag from the surviving count.
    pub const fn new(derived: bool, matched: Grade) -> Self {
        Self { derived, matched }
    }

    /// Keep the restrictions and missing evidence of every ancestor.
    #[must_use]
    pub const fn derive(self, relative: Grade) -> Self {
        Self::new(true, self.matched.and(relative))
    }

    pub const fn permits(self, purpose: Purpose) -> bool {
        match purpose {
            Purpose::StaticMatch => matches!(self.matched, Grade::Pass),
            Purpose::HazardInput => !self.derived,
            Purpose::Clearance | Purpose::ReceiverPose => false,
        }
    }
}

/// Result at the unique, independently checked order boundary.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Order {
    /// A verified refusal before taking the job.
    Declined,
    Claimed,
    /// Delivery, identity, or outcome cannot be established.
    Unknown,
}

#[derive(Debug, Default)]
enum Occupancy {
    #[default]
    Asking,
    Unresolved,
    Claimed(Digest),
    Stopped(Digest),
    Released,
}

/// One request for one passage, with any number of pre-claim refusals.
/// Keep a unique instance at the route owner. Dropping it has no external
/// effect. A new request still needs a separate check of all older claims.
#[derive(Debug, Default)]
pub struct Passage(Occupancy);

impl Passage {
    pub const fn new() -> Self {
        Self(Occupancy::Asking)
    }

    /// A different helper can only be tried before the first possible claim.
    pub const fn may_ask_next(&self) -> bool {
        matches!(self.0, Occupancy::Asking)
    }

    /// This request's outstanding responsibility only.
    pub const fn held(&self) -> bool {
        !matches!(self.0, Occupancy::Asking | Occupancy::Released)
    }

    /// Record the outcome once. Authenticate refusals and deduplicate
    /// attempts at the owner. Serialize dispatch and this transition.
    #[must_use]
    pub fn record(&mut self, order_id: Digest, outcome: Order) -> bool {
        if !self.may_ask_next() {
            return false;
        }
        self.0 = match outcome {
            Order::Declined => Occupancy::Asking,
            Order::Claimed => Occupancy::Claimed(order_id),
            Order::Unknown => Occupancy::Unresolved,
        };
        true
    }

    /// Record a verified independent stop for the accepted order. A stop
    /// alone retains the claim. An unresolved order needs reconciliation.
    #[must_use]
    pub fn stop(&mut self, order_id: Digest, stop_id: Digest, verdict: Grade) -> bool {
        if verdict != Grade::Pass
            || stop_id == order_id
            || !matches!(self.0, Occupancy::Claimed(id) if id == order_id)
        {
            return false;
        }
        self.0 = Occupancy::Stopped(stop_id);
        true
    }

    /// Retire this claim using a separate exit witness for the exact stop.
    /// Subsequent requests and local recovery are reviewed independently.
    #[must_use]
    pub fn exit(&mut self, stop_id: Digest, verdict: Grade) -> bool {
        if verdict != Grade::Pass || !matches!(self.0, Occupancy::Stopped(id) if id == stop_id) {
            return false;
        }
        self.0 = Occupancy::Released;
        true
    }
}
