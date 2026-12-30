//! Latching dependency check for an already selected Capability 1 plan.
//! The platform supplies the live facts and owns cancellation, reservations,
//! the execution clock and the final hardware interlock. No I/O or allocation.
use crate::{Digest, MAX_TIME};

/// Report this identity only while all selected endpoints, evidence, working
/// conditions and exclusive claims still hold. Otherwise report `None`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Live {
    pub binding: Digest,
    pub plan: Digest,
    pub epoch: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Loss {
    Clock,
    Missing,
    Replaced,
    Expired,
}

impl core::fmt::Display for Loss {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        f.write_str(match self {
            Self::Clock => "dependency_clock",
            Self::Missing => "dependency_missing",
            Self::Replaced => "dependency_replaced",
            Self::Expired => "dependency_expired",
        })
    }
}

/// One guard per binding. The first loss permanently retires this path.
/// A successful check never grants a command or acknowledges an earlier one.
#[derive(Debug)]
pub struct Guard {
    expected: Live,
    last: u64,
    delay: u64,
    until: u64,
    loss: Option<Loss>,
}

impl Guard {
    /// Use trusted values from the installed plan and binding.
    pub fn arm(expected: Live, at: u64, delay: u64, until: u64) -> Result<Self, Loss> {
        if expected.epoch == 0 || at > MAX_TIME || delay > MAX_TIME || until > MAX_TIME {
            return Err(Loss::Clock);
        }
        let mut guard = Self {
            expected,
            last: at,
            delay,
            until,
            loss: None,
        };
        guard.check(at, Some(expected))?;
        Ok(guard)
    }

    /// Check before using an input and again at the final write. On error
    /// veto the endpoint, invoke the declared fallback and preserve in-flight
    /// uncertainty. Drive this even during silence.
    pub fn check(&mut self, now: u64, current: Option<Live>) -> Result<(), Loss> {
        if let Some(loss) = self.loss {
            return Err(loss);
        }
        let loss = if now < self.last || now > MAX_TIME {
            Loss::Clock
        } else if current.is_none() {
            Loss::Missing
        } else if current != Some(self.expected) {
            Loss::Replaced
        } else if now + self.delay >= self.until {
            Loss::Expired
        } else {
            self.last = now;
            return Ok(());
        };
        self.loss = Some(loss);
        Err(loss)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const LIVE: Live = Live {
        binding: [8; 32],
        plan: [7; 32],
        epoch: 9,
    };

    #[test]
    fn losses_latch_even_after_reconnection() {
        for (time, live, why) in [
            (100, None, Loss::Missing),
            (
                100,
                Some(Live {
                    binding: [0; 32],
                    ..LIVE
                }),
                Loss::Replaced,
            ),
            (
                100,
                Some(Live {
                    plan: [0; 32],
                    ..LIVE
                }),
                Loss::Replaced,
            ),
            (100, Some(Live { epoch: 10, ..LIVE }), Loss::Replaced),
            (99, Some(LIVE), Loss::Clock),
            (109, Some(LIVE), Loss::Expired),
            (MAX_TIME + 1, Some(LIVE), Loss::Clock),
        ] {
            let mut guard = Guard::arm(LIVE, 95, 11, 120).unwrap();
            guard.check(100, Some(LIVE)).unwrap();
            guard.check(100, Some(LIVE)).unwrap();
            assert_eq!(guard.check(time, live), Err(why));
            assert_eq!(guard.check(101, Some(LIVE)), Err(why));
        }
    }

    #[test]
    fn exact_horizon_including_processing_cost() {
        let mut guard = Guard::arm(LIVE, MAX_TIME - 10, 9, MAX_TIME).unwrap();
        assert_eq!(guard.check(MAX_TIME - 9, Some(LIVE)), Err(Loss::Expired));
        assert_eq!(
            Guard::arm(LIVE, 1, MAX_TIME, MAX_TIME).unwrap_err(),
            Loss::Expired
        );
        assert_eq!(Guard::arm(LIVE, 1, 0, u64::MAX).unwrap_err(), Loss::Clock);
    }
}
