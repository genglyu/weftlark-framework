//! Allocation-free temporal checks for one optional Sampling 1 opportunity.
//!
//! Validate the binding, source, identity and calibration before using this
//! module. A usable datum confers no authority to write, resume or accept.
//! The platform still checks the full observation at the actual commit.
use crate::{Grade, MAX_TIME};

pub mod discrimination;

/// The two absolute cutoffs are inclusive. The sample lifetime is exclusive.
/// All values use the same trusted execution clock, in nanoseconds.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Window {
    pub opened_ns: u64,
    pub decide_by_ns: u64,
    pub effect_by_ns: u64,
    /// Conservative budget from using the observation to affecting the task.
    pub response_ns: u64,
    pub ttl_ns: u64,
}

/// Facts available by the assessment time. Do not fill these from a forecast.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Frame {
    pub sampled_ns: u64,
    pub error_ns: u64,
    pub arrived_ns: Option<u64>,
    pub ready_ns: Option<u64>,
    pub quality: Grade,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    Skipped,
    Pending,
    Available,
    Fallback(Reason),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reason {
    DecisionLate,
    EffectLate,
    Stale,
    Missing,
    NotReady,
    Quality,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    InvalidTime,
    InvalidWindow,
    UnexpectedFrame,
    InvalidTimeline,
}

impl Window {
    /// Check a bound opportunity even when no frame arrived. Evaluate again
    /// at use, and retire the opportunity on use, skip, cancellation or fallback.
    pub fn assess(
        &self,
        requested: bool,
        frame: Option<Frame>,
        now_ns: u64,
    ) -> Result<Status, Error> {
        use Reason::*;
        use Status::*;
        if [
            self.opened_ns,
            self.decide_by_ns,
            self.effect_by_ns,
            self.response_ns,
            self.ttl_ns,
            now_ns,
        ]
        .iter()
        .any(|&n| n > MAX_TIME)
        {
            return Err(Error::InvalidTime);
        }
        if self.opened_ns > self.decide_by_ns
            || self.decide_by_ns > self.effect_by_ns
            || now_ns < self.opened_ns
            || self.ttl_ns == 0
        {
            return Err(Error::InvalidWindow);
        }
        if !requested {
            return if frame.is_none() {
                Ok(Skipped)
            } else {
                Err(Error::UnexpectedFrame)
            };
        }
        let mut stale = false;
        if let Some(f) = frame {
            if f.sampled_ns > MAX_TIME
                || f.error_ns > MAX_TIME
                || f.arrived_ns.is_some_and(|t| t > MAX_TIME)
                || f.ready_ns.is_some_and(|t| t > MAX_TIME)
            {
                return Err(Error::InvalidTime);
            }
            // All operand pairs fit u64, including at the maximum wire time.
            let lower = f
                .sampled_ns
                .checked_sub(f.error_ns)
                .ok_or(Error::InvalidTimeline)?;
            let arrival = f.arrived_ns.unwrap_or(now_ns);
            if lower < self.opened_ns
                || f.sampled_ns + f.error_ns > arrival
                || arrival > now_ns
                || f.ready_ns
                    .is_some_and(|t| f.arrived_ns.is_none() || t < arrival || t > now_ns)
                || (f.ready_ns.is_none() && f.quality != Grade::Unknown)
            {
                return Err(Error::InvalidTimeline);
            }
            stale = now_ns >= lower + self.ttl_ns;
        }
        let effect = now_ns + self.response_ns;
        let last = now_ns == self.decide_by_ns || effect == self.effect_by_ns;
        Ok(match frame {
            _ if now_ns > self.decide_by_ns => Fallback(DecisionLate),
            _ if effect > self.effect_by_ns => Fallback(EffectLate),
            _ if stale => Fallback(Stale),
            None if last => Fallback(Missing),
            Some(f) if f.ready_ns.is_none() && last => Fallback(NotReady),
            None | Some(Frame { ready_ns: None, .. }) => Pending,
            Some(f) if f.quality != Grade::Pass => Fallback(Quality),
            Some(_) => Available,
        })
    }
}
