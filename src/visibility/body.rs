//! A purpose-limited prediction of the observer's own body. The host authenticates
//! the installed branch and supplies conservative time and geometry bounds.
//! Nothing here edits the original acquisition or certifies an empty region.

use crate::{Digest, MAX_TIME};

/// Stable across verified uses. The context includes the receiver, tool geometry,
/// adapter and calibration. The local parameters may refer to a complete index.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Variant {
    pub family: Digest,
    pub context: Digest,
    pub program: Digest,
    pub parameters: Digest,
    pub selection: Digest,
}

/// Only the receiver's current approved choices belong in this slice.
/// Similarity and source history can suggest practice, never break a tie.
pub fn select(approved: &[Variant], family: Digest, context: Digest) -> Result<Variant, Error> {
    let mut matches = approved
        .iter()
        .filter(|v| v.family == family && v.context == context);
    let found = matches.next().ok_or(Error::Missing)?;
    if matches.next().is_some() {
        return Err(Error::Ambiguous);
    }
    Ok(*found)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Missing,
    Ambiguous,
    Mismatch,
    Timing,
    Lost,
}

/// A new attachment needs a fresh identity even for an identical tool.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Mount {
    pub binding: Digest,
    pub epoch: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Installed {
    pub variant: Variant,
    pub mount: Mount,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Capture {
    pub raw: Digest,
    pub mount: Mount,
    pub start_ns: u64,
    pub end_ns: u64,
}

/// The state evidence covers the whole exposure, including rolling shutter,
/// motion and clock uncertainty. The host verifies the actual state source and
/// the model's coverage. One command or the latest pose cannot establish this.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Projection {
    pub installed: Installed,
    pub raw: Digest,
    pub state: Digest,
    pub from_ns: u64,
    pub through_ns: u64,
    pub ready_ns: u64,
    pub until_ns: u64,
}

/// One installation. Notify the guard of interruptions even between frames.
#[derive(Debug)]
pub struct Guard {
    installed: Installed,
    since_ns: u64,
    last_ns: u64,
    lost: bool,
}

impl Guard {
    pub fn new(selected: Variant, installed: Installed, since_ns: u64) -> Result<Self, Error> {
        if installed.variant != selected {
            return Err(Error::Mismatch);
        }
        if since_ns > MAX_TIME {
            return Err(Error::Timing);
        }
        Ok(Self {
            installed,
            since_ns,
            last_ns: since_ns,
            lost: false,
        })
    }

    /// Pass None on loss of continuity, revocation or uncertain live identity.
    /// Once lost, the guard cannot be revived by plugging the same tool back in.
    pub fn tick(&mut self, now_ns: u64, live: Option<Installed>) -> Result<(), Error> {
        if self.lost || live != Some(self.installed) || now_ns < self.last_ns || now_ns > MAX_TIME {
            self.lost = true;
            return Err(Error::Lost);
        }
        self.last_ns = now_ns;
        Ok(())
    }

    /// Recheck at use. Reject stale inputs without disabling a healthy new mount.
    pub fn review(
        &mut self,
        now_ns: u64,
        live: Option<Installed>,
        capture: Capture,
        projection: Projection,
    ) -> Result<View, Error> {
        self.tick(now_ns, live)?;
        let p = projection;
        if capture.mount != self.installed.mount
            || p.installed != self.installed
            || p.raw != capture.raw
            || p.state == capture.raw
        {
            return Err(Error::Mismatch);
        }
        if !(self.since_ns <= p.from_ns
            && p.from_ns <= capture.start_ns
            && capture.start_ns <= capture.end_ns
            && capture.end_ns <= p.through_ns
            && p.through_ns <= p.ready_ns
            && p.ready_ns <= now_ns
            && now_ns < p.until_ns
            && p.until_ns <= MAX_TIME)
        {
            return Err(Error::Timing);
        }
        Ok(View {
            capture,
            projection,
        })
    }
}

/// A historical matching aid. Retain both source identities when deriving a
/// copy. Classification alone never refreshes this view. Recheck at actual use.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct View {
    capture: Capture,
    projection: Projection,
}

/// Per ray, over the full set of plausible poses. Depth increases away from
/// the sensor. Interior is the closed range of the first predicted body hit.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Footprint {
    Outside,
    Boundary,
    Interior([u32; 2]),
}

impl Footprint {
    /// One continuous projected segment on an image row. Bound each end over
    /// the entire exposure and uncertainty set. Keep gaps between fingers as
    /// gaps. If a segment may disappear the caller must use Boundary instead.
    pub fn span(x: u32, left: [u32; 2], right: [u32; 2], depth: [u32; 2]) -> Self {
        if left[0] > left[1]
            || right[0] > right[1]
            || depth[0] > depth[1]
            || left[0] > right[0]
            || left[1] > right[1]
        {
            Self::Boundary
        } else if x < left[0] || x > right[1] {
            Self::Outside
        } else if left[1] <= x && x <= right[0] {
            Self::Interior(depth)
        } else {
            Self::Boundary
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Hint {
    /// No predicted body coverage. Does not imply a target.
    Unmasked,
    /// Possible coverage, overlapping bounds or inconsistent intervals.
    Uncertain,
    /// The model projects the body here. A monocular image alone cannot
    /// exclude an object between the camera and the body.
    Projected,
    /// A return in front of the body. Keep it for interpretation.
    Foreground,
    /// Depth agrees with the model. A flush object could still be present.
    Consistent,
    /// A return behind a predicted opaque surface. Recheck the model or data.
    Conflict,
}

impl View {
    pub fn capture(&self) -> Capture {
        self.capture
    }

    pub fn projection(&self) -> Projection {
        self.projection
    }

    /// Reuse requires a fresh check of the same original evidence.
    pub fn recheck(
        &self,
        guard: &mut Guard,
        now_ns: u64,
        live: Option<Installed>,
    ) -> Result<(), Error> {
        guard
            .review(now_ns, live, self.capture, self.projection)
            .map(|_| ())
    }

    /// Both bounds use the same receiver-defined units. No hint establishes
    /// identity, visibility behind a surface, or permission to discard raw data.
    pub fn classify(&self, footprint: Footprint, measured: Option<[u32; 2]>) -> Hint {
        use Hint::*;
        if measured.is_some_and(|[a, b]| a > b) {
            return Uncertain;
        }
        match (footprint, measured) {
            (Footprint::Outside, _) => Unmasked,
            (Footprint::Interior([near, far]), None) if near <= far => Projected,
            (Footprint::Interior([near, far]), Some([lo, hi])) if near <= far => {
                if hi < near {
                    Foreground
                } else if lo > far {
                    Conflict
                } else if near <= lo && hi <= far {
                    Consistent
                } else {
                    Uncertain
                }
            }
            _ => Uncertain,
        }
    }
}
