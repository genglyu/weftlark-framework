//! Evidence Window 1. Join passive observations from one stream to the
//! receiver's predeclared slots. Validate every report before exposing any
//! values. The domain owns units, coverage, calibration and error bounds.
//! No observation here can authorize a write or close a task.

use weftlark::{Grade, Id, MAX_TIME};

/// Receiver-owned identities, including epochs. Expand `plan` to the
/// question, target interval, old history binding, model and budgets.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Binding {
    pub plan: Id,
    pub run: Id,
    pub source: Id,
    pub calibration: Id,
    pub clock: Id,
}

#[derive(Clone, Copy, Debug)]
pub struct Slot {
    pub from_ns: u64,
    pub through_ns: u64,
    /// Event order within a tick, checked even for exact timestamps.
    pub phase: Id,
}

#[derive(Clone, Copy, Debug)]
pub struct Window<'a> {
    pub binding: Binding,
    pub slots: &'a [Slot],
    /// Inclusive last use, on the receiver's clock.
    pub deadline_ns: u64,
}

/// The host must inspect originals and their roots before constructing a
/// report. Keep cause and cost records even when a measurement is missing.
#[derive(Clone, Copy, Debug)]
pub enum Report<'a, T> {
    Skip,
    Miss,
    Sample {
        binding: &'a Binding,
        /// Original source sequence, never a delivery number.
        seq: u64,
        phase: Id,
        low_ns: u64,
        high_ns: u64,
        ready_ns: u64,
        value: T,
    },
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Invalid,
    Obsolete,
    Time,
    Binding,
    Phase,
    Order,
}

#[derive(Debug)]
#[must_use]
pub struct Checked<'a, T> {
    reports: &'a [Report<'a, T>],
    pub attempts: usize,
    pub valid: usize,
}

impl<'a, T> Checked<'a, T> {
    /// Preserve the original slot positions. None adds no constraint.
    pub fn values(&self) -> impl ExactSizeIterator<Item = Option<&'a T>> {
        self.reports.iter().map(|report| match report {
            Report::Sample { value, .. } => Some(value),
            Report::Miss | Report::Skip => None,
        })
    }
}

impl Window<'_> {
    /// Validate one snapshot in linear time and constant extra space.
    /// Obtain `current` from independent host state at the instant of use.
    /// Supply None on lost continuity, invalid source assumptions or revocation.
    /// An error invalidates this whole join. Never discard contrary evidence.
    pub fn review<'a, T>(
        &self,
        current: Option<Binding>,
        now_ns: u64,
        reports: &'a [Report<'a, T>],
    ) -> Result<Checked<'a, T>, Error> {
        let key = self.binding;
        let Some(last) = self.slots.last() else {
            return Err(Error::Invalid);
        };
        if ![key.plan, key.run, key.source, key.calibration, key.clock]
            .iter()
            .all(Id::valid)
            || self.deadline_ns > MAX_TIME
            || last.through_ns > self.deadline_ns
            || reports.len() != self.slots.len()
            || self
                .slots
                .iter()
                .any(|s| !s.phase.valid() || s.from_ns > s.through_ns)
            || self
                .slots
                .windows(2)
                .any(|s| s[0].through_ns >= s[1].from_ns)
        {
            return Err(Error::Invalid);
        }
        if current != Some(key) {
            return Err(Error::Obsolete);
        }
        if !(last.through_ns..=self.deadline_ns).contains(&now_ns) {
            return Err(Error::Time);
        }

        let mut checked = Checked {
            reports,
            attempts: 0,
            valid: 0,
        };
        let mut previous = 0;
        for (slot, report) in self.slots.iter().zip(reports) {
            match report {
                Report::Skip => continue,
                Report::Miss => checked.attempts += 1,
                Report::Sample {
                    binding,
                    seq,
                    phase,
                    low_ns,
                    high_ns,
                    ready_ns,
                    ..
                } => {
                    if **binding != key {
                        return Err(Error::Binding);
                    }
                    if *phase != slot.phase {
                        return Err(Error::Phase);
                    }
                    if *low_ns < slot.from_ns
                        || low_ns > high_ns
                        || *high_ns > slot.through_ns
                        || high_ns > ready_ns
                        || *ready_ns > now_ns
                    {
                        return Err(Error::Time);
                    }
                    if *seq <= previous {
                        return Err(Error::Order);
                    }
                    previous = *seq;
                    checked.attempts += 1;
                    checked.valid += 1;
                }
            }
        }
        Ok(checked)
    }
}

/// No compatible explanation. Investigate contradictory evidence or a bad
/// model. Never accept an empty set by universal quantification.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Conflict;

/// Feed one grade for each explanation jointly consistent with the entire
/// history and all accepted slots. Include Unknown for uncovered possibilities.
/// A mixture of grades stays unknown. No independence between slots is assumed.
#[derive(Default, Debug)]
pub struct Consensus(Option<Grade>);

impl Consensus {
    pub fn include(&mut self, grade: Grade) {
        self.0 = Some(match self.0 {
            Some(old) if old != grade => Grade::Unknown,
            _ => grade,
        });
    }

    pub fn result(&self) -> Result<Grade, Conflict> {
        self.0.ok_or(Conflict)
    }
}
