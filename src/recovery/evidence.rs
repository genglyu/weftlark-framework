//! Bounds for a resource that declines at an unknown constant rate per unit
//! of exposure. This optional model is one way of evaluating a proposed path.
//! It is neither a generic failure classifier nor permission to start a run.
//!
//! The host must prove that both measurements refer to the same quantity,
//! that exposure is known and that the model holds through the entire path.
//! All measurement and calibration errors must already be in the intervals.

use crate::Grade;

/// Inclusive interval in a caller-chosen integer unit.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Band {
    pub low: u32,
    pub high: u32,
}

impl Band {
    /// Compare a conservative interval with an inclusive minimum.
    pub fn grade(self, required: u32) -> Grade {
        if self.low > self.high {
            Grade::Unknown
        } else if self.low >= required {
            Grade::Pass
        } else if self.high < required {
            Grade::Fail
        } else {
            Grade::Unknown
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Malformed,
    /// No admissible trajectory explains the evidence. Recheck the model
    /// and the originals. Do not silently discard the earlier observation.
    Conflict,
}

/// Bound the minimum remaining quantity over the next `remaining` units.
///
/// The model is `max(floor, initial - rate * exposure)` with one fixed **real**
/// rate in `[0, max_rate]`. The optional pair is the earlier reading and the
/// exposure accumulated since it. Zero exposure cannot establish a rate.
/// Products of two u32 values fit in u64. Endpoints round outwards.
pub fn forecast(
    current: Band,
    earlier: Option<(Band, u32)>,
    remaining: u32,
    floor: u32,
    max_rate: u32,
) -> Result<Band, Error> {
    if current.low > current.high || earlier.is_some_and(|(b, _)| b.low > b.high) {
        return Err(Error::Malformed);
    }
    let cap = u64::from(max_rate);
    let future = u64::from(remaining);
    let mut low = u64::from(current.low.max(floor));
    let mut high = u64::from(current.high);
    let mut max_loss = cap * future;
    let mut min_loss = 0;
    if let Some((old, span)) = earlier {
        let start_min = u64::from(old.low.max(floor));
        let start_max = u64::from(old.high);
        let span = u64::from(span);
        low = low.max(start_min.saturating_sub(cap * span));
        high = high.min(start_max);
        if low > high {
            return Err(Error::Conflict);
        }
        if span != 0 {
            // Lowest current level pairs with the greatest compatible loss.
            // At the floor all future levels are the floor, even if the
            // earlier loss was clipped. No exact rate is inferred there.
            max_loss = max_loss.min(((start_max - low) * future).div_ceil(span));
            min_loss = (start_min.saturating_sub(high) * future) / span;
        }
    } else if low > high {
        return Err(Error::Conflict);
    }
    Ok(Band {
        low: (low.saturating_sub(max_loss) as u32).max(floor),
        high: (high.saturating_sub(min_loss) as u32).max(floor),
    })
}

/// Can a more precise reading of the current level alone establish coverage?
///
/// Return the greatest lower bound that *could* be obtained by learning the
/// exact current level. It is a counterfactual for choosing a measurement,
/// never the bound for the actual task. If even this value is below the
/// requirement, seek evidence about the rate or consider a different plan.
pub fn best_local_lower(
    current: Band,
    earlier: Option<(Band, u32)>,
    remaining: u32,
    floor: u32,
    max_rate: u32,
) -> Result<u32, Error> {
    // At zero remaining exposure, the upper endpoint is the largest feasible
    // current value. Raising it can only decrease the worst compatible loss.
    let best = forecast(current, earlier, 0, floor, max_rate)?.high;
    let exact = Band {
        low: best,
        high: best,
    };
    Ok(forecast(exact, earlier, remaining, floor, max_rate)?.low)
}

/// Longest integer prefix of the requested exposure that meets one minimum.
///
/// `None` means even the current level is unproved. `Some(0)` covers the
/// starting point only. The returned distance is for planning where another
/// check could fit. It does not cover stopping, a fallback, or authority to
/// move. A shorter path needs its own review with those costs included.
///
/// The predicate is monotone for this model. At most 32 bisections are
/// needed, independent of the unit chosen for the exposure.
///
/// ```
/// use weftlark::recovery::evidence::{Band, covered_prefix};
/// let now = Band { low: 580_000, high: 670_000 };
/// assert_eq!(covered_prefix(now, None, 44, 10_000, 30_000, 310_523), Ok(Some(8)));
/// let prior = Some((now, 36));
/// assert_eq!(covered_prefix(now, prior, 44, 10_000, 30_000, 310_523), Ok(Some(44)));
/// ```
pub fn covered_prefix(
    current: Band,
    earlier: Option<(Band, u32)>,
    remaining: u32,
    floor: u32,
    max_rate: u32,
    required: u32,
) -> Result<Option<u32>, Error> {
    let at = |distance| forecast(current, earlier, distance, floor, max_rate);
    if at(0)?.low < required {
        return Ok(None);
    }
    let mut low = 0;
    let mut high = remaining;
    while low < high {
        let mid = low + (high - low).div_ceil(2);
        if at(mid)?.low >= required {
            low = mid;
        } else {
            high = mid - 1;
        }
    }
    Ok(Some(low))
}
