//! Choose from a frozen menu using only evidence available before the decision.
//! Later paired outcomes belong to the offline review in protocol/examples/learning/coverage.md.
//! A choice is a proposal. It cannot resolve a device binding or grant authority.

use crate::Grade;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Checks,
    Current,
    Retain,
}

/// One information group. Each row is a prerequisite, each column a plan.
/// The host fixes the column order and validates provenance, freshness and
/// the costs of switching from the current plan before constructing this view.
#[derive(Debug)]
pub struct Menu<'a, R> {
    checks: &'a [R],
    width: usize,
    current: Option<usize>,
    retain: Option<&'a [bool]>,
}

impl<'a, R: AsRef<[Grade]>> Menu<'a, R> {
    /// Omit the mask for the full menu. A mask never renumbers columns.
    pub fn new(
        checks: &'a [R],
        current: Option<usize>,
        retain: Option<&'a [bool]>,
    ) -> Result<Self, Error> {
        let width = checks.first().ok_or(Error::Checks)?.as_ref().len();
        if width == 0 || checks.iter().any(|row| row.as_ref().len() != width) {
            return Err(Error::Checks);
        }
        if current.is_some_and(|i| i >= width) {
            return Err(Error::Current);
        }
        if retain.is_some_and(|mask| mask.len() != width) {
            return Err(Error::Retain);
        }
        Ok(Self {
            checks,
            width,
            current,
            retain,
        })
    }

    fn qualifies(&self, i: usize) -> bool {
        self.retain.is_none_or(|mask| mask[i])
            && self.checks.iter().all(|row| row.as_ref()[i] == Grade::Pass)
    }

    /// Candidates for this decision, in the original order.
    pub fn eligible(&self) -> impl Iterator<Item = usize> + '_ {
        (0..self.width).filter(|&i| self.qualifies(i))
    }

    /// Keep the current plan if still qualified, otherwise take the first
    /// qualified alternative. None leaves the host responsible for follow-up.
    pub fn choice(&self) -> Option<usize> {
        self.current
            .filter(|&i| self.qualifies(i))
            .or_else(|| self.eligible().next())
    }
}
