//! Fit an offline event model for one declared scope and one procedure.
//! Each root gets one vote. Keep latency and all other effects together.
//! The host defines the scope, authenticates the input records, decides what
//! constitutes completion and retains the original rows for paired audits.
//! A sample frequency is neither a worst-case guarantee nor a write permit.

use std::collections::{BTreeMap, BTreeSet};
use weftlark::Grade;

/// A failed or censored attempt does not supply a time to successful delivery.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Outcome<T> {
    Completed { ticks: u64, value: T },
    Failed,
    Unknown,
}

/// Use the underlying start or collection group as the root, not the run ID.
/// The scope includes the model, conditions, procedure, time unit and rubric.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Sample<S, R, T> {
    pub scope: S,
    pub root: R,
    pub outcome: Outcome<T>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Empty,
    DuplicateRoot,
    UnexpectedRoot,
    MissingRoot,
    DifferentScope,
    ReusedRoot,
}

/// Counts retain the original denominator, including unresolved predictions.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Tally {
    pub passed: usize,
    pub failed: usize,
    pub unknown: usize,
}

/// Immutable empirical distribution. Equal joint outcomes share one bin.
/// This representation cannot answer questions about discarded trajectories,
/// paired differences between actions, or interventions during a procedure.
#[derive(Clone, Debug)]
pub struct Model<S, R, T> {
    scope: S,
    roots: BTreeSet<R>,
    bins: BTreeMap<Outcome<T>, usize>,
}

impl<S: Eq, R: Ord, T: Ord> Model<S, R, T> {
    /// Freeze the intended population separately from the results. Supply an
    /// explicit Unknown for an unresolved run rather than dropping its row.
    pub fn fit(
        scope: S,
        expected_roots: impl IntoIterator<Item = R>,
        rows: impl IntoIterator<Item = Sample<S, R, T>>,
    ) -> Result<Self, Error> {
        let mut pending = BTreeSet::new();
        for root in expected_roots {
            if !pending.insert(root) {
                return Err(Error::DuplicateRoot);
            }
        }
        if pending.is_empty() {
            return Err(Error::Empty);
        }
        let mut roots = BTreeSet::new();
        let mut bins = BTreeMap::new();
        for row in rows {
            if row.scope != scope {
                return Err(Error::DifferentScope);
            }
            if !pending.remove(&row.root) {
                return Err(if roots.contains(&row.root) {
                    Error::DuplicateRoot
                } else {
                    Error::UnexpectedRoot
                });
            }
            roots.insert(row.root);
            *bins.entry(row.outcome).or_default() += 1;
        }
        if !pending.is_empty() {
            return Err(Error::MissingRoot);
        }
        Ok(Self { scope, roots, bins })
    }

    /// Structural check only. Disjoint root IDs do not prove independence.
    pub fn check_holdout(&self, other: &Self) -> Result<(), Error> {
        if self.scope != other.scope {
            Err(Error::DifferentScope)
        } else if !self.roots.is_disjoint(&other.roots) {
            Err(Error::ReusedRoot)
        } else {
            Ok(())
        }
    }

    /// Score a fixed procedure under a new planning question. The callback
    /// must be a pure function of the joint outcome and that question.
    /// Refit if the question changes how the procedure itself would run.
    pub fn estimate(&self, current: &S, score: impl Fn(u64, &T) -> Grade) -> Result<Tally, Error> {
        if current != &self.scope {
            return Err(Error::DifferentScope);
        }
        let mut tally = Tally::default();
        for (outcome, &count) in &self.bins {
            let grade = match outcome {
                Outcome::Completed { ticks, value } => score(*ticks, value),
                Outcome::Failed => Grade::Fail,
                Outcome::Unknown => Grade::Unknown,
            };
            match grade {
                Grade::Pass => tally.passed += count,
                Grade::Fail => tally.failed += count,
                Grade::Unknown => tally.unknown += count,
            }
        }
        Ok(tally)
    }
}
