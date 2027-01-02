//! Single-flight accounting at a trusted device SDK boundary.
//!
//! One ledger belongs to one grant on one installed route. Preserve it through
//! barriers, timeouts and reconnects. Receipt correlation does not authenticate
//! a sender, check freshness at the point of use, or prove an effect or exit.
//! Persist outstanding calls outside the process if the device can outlive it.
use crate::{Buffer, Digest, Key, MAX_TIME, Storage, Write};

/// Keep this identity on the original callback, including after replacement.
/// The host binds the digest to the instance, run and frozen port configuration.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Ticket {
    pub binding: Digest,
    pub epoch: u32,
    pub key: Key,
    pub seq: u32,
}

/// Evidence about one write at the agreed device boundary. An enqueue
/// acknowledgement alone is insufficient to produce either definite answer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Delivery {
    Written,
    Unwritten,
    Unknown,
}

/// Additional veto for a serial adapter. Only the original writer may call
/// `begin`, synchronously in [`try_write`](crate::Platform::try_write).
/// Keep the ledger and the actual handoff under the same serialization.
#[derive(Debug)]
pub struct Ledger {
    cursor: Ticket,
    outstanding: bool,
    report: Option<Delivery>,
    retired: bool,
}

impl Ledger {
    /// Use the full installed binding and a fresh, already checked grant.
    pub fn new(binding: Digest, epoch: u32, key: Key) -> Option<Self> {
        (epoch != 0 && key.resource.valid() && key.task.valid() && key.generation != 0).then_some(
            Self {
                cursor: Ticket {
                    binding,
                    epoch,
                    key,
                    seq: 0,
                },
                outstanding: false,
                report: None,
                retired: false,
            },
        )
    }

    /// Record the call before crossing the SDK boundary. A refusal leaves
    /// the ledger unchanged. This method alone cannot authorize dispatch.
    #[must_use]
    pub fn begin<S: Storage>(&mut self, write: &Write<S>) -> Option<Ticket> {
        if self.retired
            || self.outstanding
            || write.key != self.cursor.key
            || write.values.is_empty()
            || write.seq <= self.cursor.seq
            || write.starts_ns >= write.ends_ns
            || write.ends_ns > MAX_TIME
        {
            return None;
        }
        self.cursor.seq = write.seq;
        self.outstanding = true;
        self.report = None;
        Some(self.cursor)
    }

    /// Apply one trusted report. Unknown latches retirement and preserves
    /// the call. Only a definite report with the same ticket can settle it.
    /// A negative or uncertain report also requires the host to stop the
    /// grant and run the installation's local protection.
    #[must_use]
    pub fn record(&mut self, ticket: Ticket, delivery: Delivery) -> bool {
        if self.pending() != Some(ticket) || self.report == Some(delivery) {
            return false;
        }
        self.retired |= delivery != Delivery::Written;
        self.outstanding = delivery == Delivery::Unknown;
        self.report = Some(delivery);
        true
    }

    /// Permanent for this grant. Pausing for advice is a separate operation.
    pub fn retire(&mut self) {
        self.retired = true;
    }

    pub fn retired(&self) -> bool {
        self.retired
    }

    /// Absence of an outstanding SDK call is only one prerequisite for exit.
    pub fn pending(&self) -> Option<Ticket> {
        self.outstanding.then_some(self.cursor)
    }

    pub fn last(&self) -> Option<(Ticket, Option<Delivery>)> {
        (self.cursor.seq != 0).then_some((self.cursor, self.report))
    }
}
