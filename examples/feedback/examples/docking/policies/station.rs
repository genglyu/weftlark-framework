//! Fixed candidate v3b, using the very same dynamics search as v2.
//! The verifier receives only original frames and optional measurements.
use super::{Boundary, DRIVE, END, Frame, State, Verdict, infer, judge2};
use weftlark_supervision::evidence_window::{Conflict, Consensus};

// 0.05 mm quantization plus one count of measurement error.
const RADIUS: f64 = 0.15;

pub fn judge(history: &[Frame], station: [Option<i16>; 5]) -> Result<Verdict, Conflict> {
    if history.len() != END + 1 {
        return Ok(Verdict::Unknown);
    }
    let Some(anchor) = station.iter().rposition(Option::is_some) else {
        return Ok(judge2(history));
    };
    let mut votes = Consensus::default();
    infer(Boundary, history, |s, drag| {
        if votes.result() == Ok(Verdict::Unknown) {
            return;
        }
        // For fixed dynamics there is at most one integer initial position
        // within the anchor interval. Undo at most four coast steps to find
        // it. Rounding here proposes a start only; all decisions use a
        // forward replay in the specified arithmetic order.
        let (mut dx, mut v) = (s.x, s.v);
        for t in (END - 4 + anchor + 1..=END).rev() {
            dx -= v;
            if t == s.impulse {
                v -= f64::from(s.kick);
            }
            v /= drag;
        }
        let centre = f64::from(station[anchor].unwrap()) / 10.0 - dx;
        let start = centre.round() as i16;
        if (centre - f64::from(start)).abs() > RADIUS + 1e-6
            || start < (s.lo - 6).max(-150)
            || start > (s.hi + 6).min(-60)
        {
            return;
        }
        if let Some(pass) = compatible_finish(history, &station, s, drag, start, &[]) {
            votes.include(if pass { Verdict::Pass } else { Verdict::Fail });
        }
    });
    votes.result()
}

/// Post-study control. Apply even the extra camera rounding check, with
/// no new information. Retain every possible integer start.
pub fn recheck(history: &[Frame]) -> Result<Verdict, Conflict> {
    let mut votes = Consensus::default();
    infer(Boundary, history, |s, drag| {
        for start in (s.lo - 6).max(-150)..=(s.hi + 6).min(-60) {
            if votes.result() == Ok(Verdict::Unknown) {
                return;
            }
            if let Some(pass) = compatible_finish(history, &[None; 5], s, drag, start, &[]) {
                votes.include(if pass { Verdict::Pass } else { Verdict::Fail });
            }
        }
    });
    votes.result()
}

pub(super) fn compatible_finish(
    history: &[Frame],
    station: &[Option<i16>; 5],
    s: State,
    drag: f64,
    start: i16,
    arrivals: &[Option<(usize, i16)>],
) -> Option<bool> {
    let (mut x, mut v) = (f64::from(start), 0.0);
    let mut positions = [0.0; END + 1];
    positions[0] = x;
    let mut pass = true;
    for f in &history[1..] {
        if f.tick <= DRIVE {
            v += s.a * (s.g * f64::from(f.command) - v);
        } else {
            v *= drag;
        }
        if f.tick == s.impulse {
            v += f64::from(s.kick);
        }
        x += v;
        positions[f.tick] = x;
        if f.tick >= END - 4
            && let Some(c) = station[f.tick - (END - 4)]
            && (x.abs() > 20.0 || (x - f64::from(c) / 10.0).abs() > RADIUS + 1e-9)
        {
            return None;
        }
        if f.tick >= END - 3 {
            pass &= x.abs() <= 5.0 && v.abs() <= 0.5;
        }
    }
    // Recheck the fixed integer camera bias at half-way rounding ties.
    // Use the sample timestamp, never the delayed arrival timestamp.
    let biases = (s.lo - start).max(-6)..=(s.hi - start).min(6);
    let fits = biases.into_iter().any(|b| {
        history
            .iter()
            .filter_map(|f| f.camera)
            .chain(arrivals.iter().flatten().copied())
            .all(|(t, c)| ((positions[t] + f64::from(b)).round() - f64::from(c)).abs() <= 1.0)
    });
    fits.then_some(pass)
}
