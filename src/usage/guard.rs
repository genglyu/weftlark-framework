//! Use 2 keeps past observation and prospective protection separate.
//! The trusted platform authenticates the evidence and enforces the selected
//! protection mechanism. These checks alone cannot serialize a device write.

use super::{Actual, Attempt, Check, Coverage, Decision, Fact, Report, Requirement, Window};
use crate::{Digest, Grade, Id, MAX_TIME};

/// Protection selected at installation. A directory is never a protection mode.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GuardMode {
    /// Observation, local veto and irreversible use form one indivisible event.
    Atomic,
    /// An independently enforced inhibit remains effective throughout the gap.
    Interlock,
    /// A domain guarantee covers the whole interval. Ineligible for authority.
    Invariant,
}

impl GuardMode {
    /// Checks just the prospective part. The end of protection is exclusive.
    /// An already observed span, a latency measurement or a directory read
    /// cannot by itself supply this guarantee.
    pub fn covers(self, at_ns: u64, bound_ns: u64, protected_until_ns: Option<u64>) -> bool {
        if at_ns > MAX_TIME || bound_ns > MAX_TIME {
            return false;
        }
        match self {
            Self::Atomic => bound_ns == 0 && protected_until_ns.is_none(),
            Self::Interlock | Self::Invariant => {
                protected_until_ns.is_some_and(|end| end <= MAX_TIME && at_ns + bound_ns < end)
            }
        }
    }
}

/// How the check learned about the dependency.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GuardBasis {
    Directory,
    Monitor,
}

/// Authenticated projection of a single guard report. Retain the original
/// proof at the adapter. `coverage` ends at the current check, never later.
#[derive(Clone, Copy, Debug)]
pub struct GuardEvidence {
    pub basis: GuardBasis,
    pub coverage: Coverage,
    pub protected_until_ns: Option<u64>,
}

/// One obligation derived from the approved selection, not from incoming reports.
/// `seal` is H({"guard": original_name, "intent": H(intent)}). Bind the monitor,
/// epoch, upstream and protection method in the intent before first use.
#[derive(Clone, Copy, Debug)]
pub struct Guard {
    pub name: Id,
    pub intent: Digest,
    pub seal: Digest,
    pub since_ns: u64,
    pub mode: GuardMode,
}

impl Guard {
    fn refuse(self, now: u64, cost: u64, evidence: Option<GuardEvidence>) -> Option<&'static str> {
        let Some(report) = evidence else {
            return Some("guard_missing");
        };
        let span = report.coverage;
        if span.seal != self.seal {
            return Some("guard_changed");
        }
        if span.intact == Grade::Fail {
            return Some("guard_lost");
        }
        if report.basis == GuardBasis::Directory {
            return Some("guard_indirect");
        }
        if span.from_ns != self.since_ns || self.since_ns > now || span.through_ns != now {
            return Some("guard_gap");
        }
        if span.intact != Grade::Pass {
            return Some("guard_unknown");
        }
        if !self.mode.covers(now, cost, report.protected_until_ns) {
            return Some("guard_uncovered");
        }
        None
    }
}

/// One Use 2 candidate, with the same one-shot lifecycle as [`Attempt`].
/// The inner attempt cannot be taken out or resumed without the guards.
/// All guard checks and all fact checks are bounded by caller-supplied slices.
pub struct GuardedAttempt<'a> {
    inner: Attempt<'a>,
    guards: &'a [Guard],
}

impl<'a> GuardedAttempt<'a> {
    /// Prepare outside the time-critical loop. Supply guards and requirements
    /// in original ASCII name order. Installers must order interned names
    /// before replacing them with [`Id::handle`] values.
    pub fn new(window: Window, rules: &'a mut [Requirement], guards: &'a [Guard]) -> Option<Self> {
        let mut authority = false;
        let mut short_name = None;
        for (i, guard) in guards.iter().enumerate() {
            if !guard.name.valid()
                || guard.intent != window.intent
                || guard.since_ns >= window.expires_ns
                || guards[..i]
                    .iter()
                    .any(|g| g.name == guard.name || g.seal == guard.seal)
            {
                return None;
            }
            let name = guard.name.as_str();
            if !name.starts_with('@') {
                if short_name.is_some_and(|last| last >= name) {
                    return None;
                }
                short_name = Some(name);
            }
            if name == "authority" {
                if guard.since_ns != window.accepted_ns || guard.mode == GuardMode::Invariant {
                    return None;
                }
                authority = true;
            }
        }
        if !authority {
            return None;
        }
        Some(Self {
            inner: Attempt::new(window, rules)?,
            guards,
        })
    }

    /// At the last cancellable point, supply one current report per installed
    /// name. A missing report consumes this attempt just as a known loss does.
    pub fn first(
        &mut self,
        check: Check,
        evidence: impl FnMut(Id) -> Option<GuardEvidence>,
        facts: impl FnMut(Id) -> Option<Fact>,
    ) -> Decision {
        self.review(check, evidence, facts, true)
    }

    /// Close permanently on an external veto such as loss of a lease.
    /// This cannot certify whether the device was touched. Call `record`
    /// separately for the original writer evidence, including unexpected writes.
    pub fn cancel(&mut self) {
        self.inner.phase = super::Phase::Closed;
    }

    /// Preserve a real write even when guard checks had denied the attempt.
    pub fn record(&mut self, actual: Option<Actual>) -> Report {
        self.inner.record(actual)
    }

    /// Continue checking every guard, including authority, after a confirmed write.
    pub fn watch(
        &mut self,
        check: Check,
        evidence: impl FnMut(Id) -> Option<GuardEvidence>,
        facts: impl FnMut(Id) -> Option<Fact>,
    ) -> Decision {
        self.review(check, evidence, facts, false)
    }

    fn review(
        &mut self,
        check: Check,
        mut evidence: impl FnMut(Id) -> Option<GuardEvidence>,
        facts: impl FnMut(Id) -> Option<Fact>,
        first: bool,
    ) -> Decision {
        self.inner.review(check, facts, first, |now, cost| {
            let mut unknown = None;
            for guard in self.guards {
                if let Some(reason) = guard.refuse(now, cost, evidence(guard.name)) {
                    if matches!(reason, "guard_changed" | "guard_lost") {
                        return Some((reason, guard.name));
                    }
                    unknown.get_or_insert((reason, guard.name));
                }
            }
            unknown
        })
    }
}
