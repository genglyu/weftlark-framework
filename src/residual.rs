//! Residual 1 comparison over already bound, ordered channels.
//!
//! Check the active prediction ID, action, calibration, timebase and channel
//! identities before this allocation-free step. Only Pending can be polled
//! again. The caller serializes consumption with revocation and replacement.
//! A comparison never dispatches an action or grades the task.
use crate::MAX_TIME;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Band {
    pub low: i32,
    pub high: i32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Window {
    pub issued_ns: u64,
    pub at_ns: u64,
    pub ends_ns: u64,
    pub from_ns: u64,
    pub through_ns: u64,
    pub until_ns: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Receipt {
    /// None means that the action was dispatched but delivery is uncertain.
    pub ack_ns: Option<u64>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Frame<'a> {
    pub sampled_ns: u64,
    pub error_ns: u64,
    pub ready_ns: u64,
    /// Only a passing quality check may supply the measured intervals.
    pub bands: Option<&'a [Band]>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reason {
    NoWrite,
    Unconfirmed,
    Missing,
    Late,
    Timing,
    Quality,
    Overlap,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    Pending(Reason),
    Inconclusive(Reason),
    Consistent,
    Contradicted,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    InvalidWindow,
    InvalidBands,
    WrongFrame,
    WrongChannels,
    InvalidTimeline,
}

/// Check only interval order. Names and units belong to the installation.
pub fn valid(bands: &[Band]) -> bool {
    !bands.is_empty() && bands.iter().all(|b| b.low <= b.high)
}

impl Window {
    pub fn valid(&self, now_ns: u64) -> bool {
        self.issued_ns <= self.at_ns
            && self.at_ns < self.ends_ns
            && self.ends_ns <= self.from_ns
            && self.from_ns <= self.through_ns
            && self.through_ns < self.until_ns
            && self.until_ns <= MAX_TIME
            && (self.issued_ns..=MAX_TIME).contains(&now_ns)
    }

    /// The sample window is closed. The local decision deadline is exclusive.
    pub fn assess(
        &self,
        expected: &[Band],
        write: Option<Receipt>,
        frame: Option<Frame<'_>>,
        now_ns: u64,
    ) -> Result<Status, Error> {
        use Error::*;
        use Reason::*;
        use Status::*;
        let measured = frame.and_then(|f| f.bands);
        if !valid(expected) || measured.is_some_and(|b| !valid(b)) {
            return Err(InvalidBands);
        }
        if !self.valid(now_ns) {
            return Err(InvalidWindow);
        }
        if write.is_none() && frame.is_some() {
            return Err(WrongFrame);
        }
        if measured.is_some_and(|b| b.len() != expected.len()) {
            return Err(WrongChannels);
        }
        let awaiting = |r| {
            if now_ns < self.until_ns {
                Pending(r)
            } else {
                Inconclusive(r)
            }
        };
        let Some(receipt) = write else {
            return Ok(awaiting(NoWrite));
        };
        if self.at_ns > now_ns
            || receipt
                .ack_ns
                .is_some_and(|t| !(self.at_ns..=now_ns).contains(&t))
        {
            return Err(InvalidTimeline);
        }
        let mut comparable = false;
        if let Some(f) = frame {
            let low = f
                .sampled_ns
                .checked_sub(f.error_ns)
                .ok_or(InvalidTimeline)?;
            let high = f
                .sampled_ns
                .checked_add(f.error_ns)
                .ok_or(InvalidTimeline)?;
            if high > f.ready_ns || f.ready_ns > now_ns {
                return Err(InvalidTimeline);
            }
            comparable = self.from_ns <= low && high <= self.through_ns;
        }
        if receipt.ack_ns.is_none() {
            return Ok(awaiting(Unconfirmed));
        }
        if frame.is_none() {
            return Ok(awaiting(Missing));
        }
        if now_ns >= self.until_ns {
            return Ok(Inconclusive(Late));
        }
        if !comparable {
            return Ok(Inconclusive(Timing));
        }
        let Some(measured) = measured else {
            return Ok(Inconclusive(Quality));
        };
        let mut status = Consistent;
        for (p, m) in expected.iter().zip(measured) {
            if m.low > p.high || m.high < p.low {
                return Ok(Contradicted);
            }
            if m.low < p.low || m.high > p.high {
                status = Inconclusive(Overlap);
            }
        }
        Ok(status)
    }
}
