//! Offline Cross Review 1. Two actions, two read-only verifiers and a separate
//! referee. No result of this module authorizes a write, promotion or exit.
//!
//! The host freezes the plan, checks the original trajectories, the source of
//! truth, isolation of the holdout and all costs. This module checks bindings
//! and counts only. IDs must share the receiver's stable namespace.
use weftlark::{Grade, Id};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Split {
    Practice,
    Challenge,
    Holdout,
}

/// A trusted plan for one stratum. Both arrays are [baseline, candidate].
/// Order the starts strictly by local Id, independently of reported outcomes.
/// For a pre-existing order, freeze a mapping to fixed-width ordinal IDs
/// before the trial. Do not sort returned rows to conceal a mismatch.
#[derive(Clone, Copy, Debug)]
pub struct Plan<'a> {
    pub id: Id,
    pub split: Split,
    pub starts: &'a [Id],
    pub actions: [Id; 2],
    pub verifiers: [Id; 2],
}

/// A run number is scoped to a planned start. Distinct actions have separate
/// runs even if the visible observations happen to match.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Trace {
    pub plan: Id,
    pub split: Split,
    pub start: Id,
    pub action: Id,
    pub run: Id,
}

/// The verifier reads only the visible portion of this exact trace.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Decision {
    pub trace: Trace,
    pub verifier: Id,
    pub verdict: Grade,
}

/// The referee records truth independently of both decisions.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Trial {
    pub trace: Trace,
    pub truth: Grade,
    pub decisions: [Decision; 2],
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    InvalidPlan,
    MissingPair(Id),
    ExtraPair,
    WrongTrace(Id),
    WrongDecision(Id),
    InconsistentReplay(Id),
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Version {
    Baseline,
    Candidate,
}

/// Same-start transitions between complete systems, including unresolved truth.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Outcome {
    pub truth: Grade,
    pub verdict: Grade,
}

const fn index(grade: Grade) -> usize {
    match grade {
        Grade::Pass => 0,
        Grade::Fail => 1,
        Grade::Unknown => 2,
    }
}

impl Outcome {
    const fn index(self) -> usize {
        index(self.truth) * 3 + index(self.verdict)
    }
}

/// Counts over exactly the planned starts. Rows for different actions and
/// verifiers reuse starts. Do not add their denominators.
/// Retain the underlying pairs for queries across all six grades. These
/// projections cannot recover arbitrary intersections of the two tables.
#[derive(Debug, Eq, PartialEq)]
pub struct Report {
    plan: Id,
    split: Split,
    starts: usize,
    // [action][truth][old verifier][new verifier]
    decisions: [[[[usize; 3]; 3]; 3]; 2],
    // Both axes use (truth, verdict) in pass / fail / unknown order.
    transitions: [[usize; 9]; 9],
    // Old unknown, same known truth, new correct. Keep both cross-readings
    // together before the two projections above discard their intersection.
    resolved: [[[usize; 3]; 3]; 2],
}

impl Report {
    pub fn plan(&self) -> Id {
        self.plan
    }
    pub fn split(&self) -> Split {
        self.split
    }
    pub fn starts(&self) -> usize {
        self.starts
    }

    /// On the same trajectory, how often did the verifier change its answer?
    pub fn decisions(&self, action: Version, truth: Grade, old: Grade, new: Grade) -> usize {
        self.decisions[action as usize][index(truth)][index(old)][index(new)]
    }

    /// Count one cell of the truth × verdict table, including unknowns.
    pub fn count(&self, action: Version, verifier: Version, truth: Grade, verdict: Grade) -> usize {
        let both = &self.decisions[action as usize][index(truth)];
        let v = index(verdict);
        match verifier {
            Version::Baseline => both[v].iter().sum(),
            Version::Candidate => both.iter().map(|row| row[v]).sum(),
        }
    }

    /// Compare the two complete systems at the same start.
    pub fn transitions(&self, old: Outcome, new: Outcome) -> usize {
        self.transitions[old.index()][new.index()]
    }

    /// Active observation example. Among old unknowns with the same known
    /// truth on both runs and a correct new verdict, count each joint result
    /// of changing only the verifier (V01) and only the action (V10).
    /// An unknown truth cannot qualify. Use `actual` for gains and losses,
    /// and `decisions` on the baseline for re-reading archived records.
    pub fn resolved(&self, truth: Grade, verifier_only: Grade, action_only: Grade) -> usize {
        self.resolved
            .get(index(truth))
            .map_or(0, |table| table[index(verifier_only)][index(action_only)])
    }

    /// Change in actual task result, irrespective of what either program said.
    pub fn actual(&self, old: Grade, new: Grade) -> usize {
        let start = index(old) * 3;
        let end = index(new) * 3;
        self.transitions[start..start + 3]
            .iter()
            .map(|row| row[end..end + 3].iter().sum::<usize>())
            .sum()
    }
}

impl Plan<'_> {
    /// Consume one pair per planned start. An incomplete or inconsistent batch
    /// never yields a partial report. Constant storage, linear in the roster.
    /// Keep audit records outside this routine, including rejected submissions.
    pub fn compare(&self, pairs: impl IntoIterator<Item = [Trial; 2]>) -> Result<Report, Error> {
        if !self.id.valid()
            || self.starts.is_empty()
            || !self
                .starts
                .iter()
                .chain(&self.actions)
                .chain(&self.verifiers)
                .all(Id::valid)
            || self.starts.windows(2).any(|pair| pair[0] >= pair[1])
        {
            return Err(Error::InvalidPlan);
        }
        let mut pairs = pairs.into_iter();
        let mut report = Report {
            plan: self.id,
            split: self.split,
            starts: self.starts.len(),
            decisions: [[[[0; 3]; 3]; 3]; 2],
            transitions: [[0; 9]; 9],
            resolved: [[[0; 3]; 3]; 2],
        };
        for &start in self.starts {
            let pair = pairs.next().ok_or(Error::MissingPair(start))?;
            for (i, trial) in pair.iter().enumerate() {
                let trace = trial.trace;
                if trace.plan != self.id
                    || trace.split != self.split
                    || trace.start != start
                    || trace.action != self.actions[i]
                    || !trace.run.valid()
                {
                    return Err(Error::WrongTrace(start));
                }
                for (judgment, &verifier) in trial.decisions.iter().zip(&self.verifiers) {
                    if judgment.trace != trace || judgment.verifier != verifier {
                        return Err(Error::WrongDecision(start));
                    }
                }
                let [old, new] = trial.decisions;
                if self.verifiers[0] == self.verifiers[1] && old != new {
                    return Err(Error::InconsistentReplay(start));
                }
                report.decisions[i][index(trial.truth)][index(old.verdict)][index(new.verdict)] +=
                    1;
            }
            if self.actions[0] == self.actions[1] {
                if pair[0] != pair[1] {
                    return Err(Error::InconsistentReplay(start));
                }
            } else if pair[0].trace.run == pair[1].trace.run {
                return Err(Error::WrongTrace(start));
            }
            let system = |i: usize| Outcome {
                truth: pair[i].truth,
                verdict: pair[i].decisions[i].verdict,
            };
            let [old, new] = [0, 1].map(system);
            report.transitions[old.index()][new.index()] += 1;
            if old.verdict == Grade::Unknown
                && old.truth != Grade::Unknown
                && old.truth == new.truth
                && new.verdict == new.truth
            {
                let verifier = pair[0].decisions[1].verdict;
                let action = pair[1].decisions[0].verdict;
                report.resolved[index(old.truth)][index(verifier)][index(action)] += 1;
            }
        }
        if pairs.next().is_some() {
            return Err(Error::ExtraPair);
        }
        Ok(report)
    }
}
