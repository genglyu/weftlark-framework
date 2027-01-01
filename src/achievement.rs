//! Optional practice feedback for a fixed set of comparable milestones.
//! See protocol/examples/learning/achievement.md. The host owns the checkpoint order, evidence,
//! retention decisions and durable history. No deployment decision is made.

use crate::Grade;

/// State of a single checkpoint over the versions actually retained in practice.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Milestone {
    current: Grade,
    // Pass if ever passed, Fail if always failed, Unknown otherwise.
    ever: Grade,
}

impl Milestone {
    /// Start at the original baseline. Replay the full history after a restart.
    pub const fn new(initial: Grade) -> Self {
        Self {
            current: initial,
            ever: initial,
        }
    }

    pub const fn current(&self) -> Grade {
        self.current
    }

    fn retain(&mut self, next: Grade) {
        use Grade::*;
        self.current = next;
        self.ever = match (self.ever, next) {
            (Pass, _) | (_, Pass) => Pass,
            (Fail, Fail) => Fail,
            _ => Unknown,
        };
    }
}

/// Paired changes for this candidate, even if discarded. Only `credit`
/// depends on the separate practice check and retention decision.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Progress {
    pub first: usize,
    pub restored: usize,
    pub lost: usize,
    pub unknown: usize,
    pub credit: usize,
}

/// Compare an independently scored candidate to the last retained version.
/// `check` covers additional requirements such as progress on fresh pairs.
/// `kept` records the host's actual choice, even if that choice earned zero.
/// Empty or inconsistent slices return `None` without changing any history.
#[must_use]
pub fn review(
    state: &mut [Milestone],
    candidate: &[Grade],
    check: Grade,
    kept: bool,
) -> Option<Progress> {
    use Grade::*;
    if state.is_empty() || state.len() != candidate.len() {
        return None;
    }
    let mut result = Progress::default();
    for (point, &next) in state.iter_mut().zip(candidate) {
        match (point.current, next) {
            (Unknown, _) | (_, Unknown) => result.unknown += 1,
            (Pass, Fail) => result.lost += 1,
            (Fail, Pass) => match point.ever {
                Fail => result.first += 1,
                Pass => result.restored += 1,
                Unknown => result.unknown += 1,
            },
            (Pass, Pass) | (Fail, Fail) => {}
        }
        if kept {
            point.retain(next);
        }
    }
    if kept && check == Pass && result.lost == 0 && result.unknown == 0 {
        result.credit = result.first;
    }
    Some(result)
}
