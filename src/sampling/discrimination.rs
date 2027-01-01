//! Which observations can resolve one proposed condition?
//!
//! Every alternative is an envelope over possible **reported** values,
//! including instrument error. Each grade concerns the same next decision.
//! This helper can narrow that set, never delegate, write, or release.
//! See protocol/examples/decisions/discrimination.md for the host's evidence obligations.

use super::{Frame, Status, Window};
use crate::residual::{Band, valid};
use crate::{Digest, Grade};

/// Ordered channels in the frozen units. Closed endpoints count as overlap.
#[derive(Clone, Copy, Debug)]
pub struct Alternative<'a> {
    pub predicted: &'a [Band],
    pub condition: Grade,
}

/// What a complete, exact reading of the reported channels could establish.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Contrast {
    /// No disagreement about this condition. Required monitoring still applies.
    Common(Grade),
    /// No observation can match both a passing and a failing alternative.
    Separated,
    /// Some possible observations cannot resolve the decision.
    Overlap,
    /// At least one alternative has no known verdict.
    Unresolved,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Shape,
    Model,
    Path,
    Fallback,
    Obsolete,
    Effect,
    Sample,
    Conflict,
}

/// Receiver evidence, independently checked at planning and at actual use.
#[derive(Clone, Copy, Debug)]
pub struct Checks {
    /// The alternatives cover the current conditions, including uncertainty.
    pub model: Grade,
    /// Obtaining the reading is itself covered, including stopping distance.
    pub path: Grade,
    /// Even a missing or inconclusive result has a protected exit or handoff.
    pub fallback: Grade,
}

impl Checks {
    fn verify(self) -> Result<(), Error> {
        if self.model != Grade::Pass {
            Err(Error::Model)
        } else if self.path != Grade::Pass {
            Err(Error::Path)
        } else if self.fallback != Grade::Pass {
            Err(Error::Fallback)
        } else {
            Ok(())
        }
    }
}

/// A real reading, bound by the receiver to this question and its originals.
/// The host checks the channel order, provenance and calibration first.
#[derive(Clone, Copy, Debug)]
pub struct Reading<'a> {
    pub question: Digest,
    pub timing: Frame,
    pub values: &'a [Band],
}

fn intersects(a: &[Band], b: &[Band]) -> bool {
    a.iter()
        .zip(b)
        .all(|(x, y)| x.low <= y.high && y.low <= x.high)
}

fn dimensions(rows: &[Alternative<'_>]) -> Result<usize, Error> {
    let width = rows.first().ok_or(Error::Shape)?.predicted.len();
    if rows
        .iter()
        .any(|r| r.predicted.len() != width || !valid(r.predicted))
    {
        return Err(Error::Shape);
    }
    Ok(width)
}

/// Optional planning analysis. Quadratic in alternatives, linear in channels.
/// A preview without checks can be used in rehearsal only.
pub fn preview(rows: &[Alternative<'_>]) -> Result<Contrast, Error> {
    dimensions(rows)?;
    if rows.iter().any(|r| r.condition == Grade::Unknown) {
        return Ok(Contrast::Unresolved);
    }
    let first = rows[0].condition;
    if rows.iter().all(|r| r.condition == first) {
        return Ok(Contrast::Common(first));
    }
    for (i, a) in rows.iter().enumerate() {
        if rows[..i]
            .iter()
            .any(|b| a.condition != b.condition && intersects(a.predicted, b.predicted))
        {
            return Ok(Contrast::Overlap);
        }
    }
    Ok(Contrast::Separated)
}

/// Conditional support for one requirement, not a decision to act.
#[derive(Debug, PartialEq, Eq)]
#[must_use]
pub struct Finding {
    pub remaining: usize,
    pub condition: Grade,
}

/// The predicate is applied to every compatible row, never the best match.
/// This pure calculation makes no claims about the source or physical path.
pub fn compare(rows: &[Alternative<'_>], values: &[Band]) -> Result<Finding, Error> {
    if dimensions(rows)? != values.len() || !valid(values) {
        return Err(Error::Shape);
    }
    let mut matching = rows.iter().filter(|r| intersects(r.predicted, values));
    let mut condition = matching.next().ok_or(Error::Conflict)?.condition;
    let mut remaining = 1;
    for row in matching {
        remaining += 1;
        if row.condition != condition {
            condition = Grade::Unknown;
        }
    }
    Ok(Finding {
        remaining,
        condition,
    })
}

/// One local opportunity. The host binds `id` to the full model, method,
/// task, attempt, ordered channels, acquisition plan and sampling window.
/// It serializes consumption with revocation and never reopens the same ID.
#[derive(Debug)]
#[must_use]
pub struct Question<'a> {
    id: Digest,
    rows: &'a [Alternative<'a>],
    window: Window,
    active: bool,
}

impl<'a> Question<'a> {
    /// Freeze before acquisition. Issuing an actuator command still requires
    /// the platform's independent delegation and final permission checks.
    pub fn open(
        id: Digest,
        rows: &'a [Alternative<'a>],
        window: Window,
        active: bool,
        checks: Checks,
    ) -> Result<Self, Error> {
        dimensions(rows)?;
        checks.verify()?;
        window
            .assess(false, None, window.opened_ns)
            .map_err(|_| Error::Sample)?;
        // A change at the opening instant still needs a strictly later sample.
        // Window::assess has already excluded endpoints above MAX_TIME.
        let earliest = window.opened_ns + u64::from(active);
        if earliest > window.decide_by_ns || window.response_ns > window.effect_by_ns - earliest {
            return Err(Error::Sample);
        }
        Ok(Self {
            id,
            rows,
            window,
            active,
        })
    }

    /// Consume once, including on failure. Poll `Window::assess` separately
    /// while awaiting a sample. In active mode supply the latest possible
    /// time of the independently confirmed physical change, never an ACK.
    /// The entire acquisition interval must be strictly after that change.
    pub fn finish(
        self,
        current: Option<Digest>,
        now_ns: u64,
        checks: Checks,
        changed_by_ns: Option<u64>,
        reading: Option<Reading<'_>>,
    ) -> Result<Finding, Error> {
        if current != Some(self.id) {
            return Err(Error::Obsolete);
        }
        checks.verify()?;
        let reading = reading.ok_or(Error::Sample)?;
        if reading.question != self.id {
            return Err(Error::Obsolete);
        }
        let timing = reading.timing;
        if self.window.assess(true, Some(timing), now_ns) != Ok(Status::Available) {
            return Err(Error::Sample);
        }
        match (self.active, changed_by_ns) {
            (false, None) => {}
            (true, Some(t))
                if self.window.opened_ns <= t && t < timing.sampled_ns - timing.error_ns => {}
            _ => return Err(Error::Effect),
        }
        compare(self.rows, reading.values)
    }
}
