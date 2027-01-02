//! Two independent proposals. One changes the approach, the other keeps the
//! v2 controller and asks for conditional readings. Both recheck camera ties.
//! Only simulator-generated, ordered prefixes are accepted by the actor.
use super::{Boundary, DRIVE, END, Frame, State, Verdict, act2, drive, infer, station};
use weftlark_supervision::evidence_window::{Conflict, Consensus};

// Project a past observation onto the reference policy for the same compatible
// motion hypothesis. No camera samples are added. For unit gain and half
// response all displacements up to DRIVE are exact dyadic rationals here.
fn prior_speed(history: &[Frame], s: State, offset: i16, center: f64) -> Option<f64> {
    let mut past = [history[0]; DRIVE + 1];
    let mut measured = [0.; DRIVE + 1];
    let mut reference = [0.; DRIVE + 1];
    let mut v = 0.;
    let mut old_v = 0.;
    let mut enc = 0.;
    for f in history {
        let i = f.tick;
        let command = if i == 0 { 0 } else { act2(&past[..i]) };
        if i > 0 {
            v += s.a * (s.g * f64::from(f.command) - v);
            old_v += s.a * (s.g * f64::from(command) - old_v);
            enc += s.scale * old_v;
            if i == s.impulse {
                v += f64::from(s.kick);
                old_v += f64::from(s.kick);
            }
            measured[i] = measured[i - 1] + v;
            reference[i] = reference[i - 1] + old_v;
        }
        let camera = if let Some((sample, c)) = f.camera {
            let b = f64::from(offset);
            let residual = c - (measured[sample] + b).round() as i16;
            if residual.abs() > 1 {
                return None;
            }
            Some((sample, (reference[sample] + b).round() as i16 + residual))
        } else {
            None
        };
        past[i] = Frame {
            tick: i,
            command,
            encoder: enc.round() as i16,
            camera,
        };
    }
    if reference[history.len() - 1] + old_v + center == 0. && old_v.abs() < 0.5 && old_v != 0. {
        Some(old_v)
    } else {
        None
    }
}

// For a = 1/2 and g = 1 the zero-command driven rest position is x + v.
// With 10 mm uncertainty a fractional residual can exclude one endpoint.
// When an impulse prevented a finite stop, try to preserve the reference
// approach direction. If x+v is off by one, one command centers it. When
// centered, [sign(v), -sign(v)] reverses a slow residual at unchanged x+v.
// The second command is left to feedback. A disagreement cancels the override.
fn restore_side(history: &[Frame]) -> Option<i16> {
    let mut choice = None;
    let mut mixed = false;
    infer(Boundary, history, |s, _| {
        if s.kick == 0 || s.v.abs() >= 0.5 || s.a != 0.5 || s.g != 1. || s.v == 0. {
            return;
        }
        for b in s.lo..=s.hi {
            let lo = (b - 6).max(-150);
            let hi = (b + 6).min(-60);
            if hi - lo != 10 {
                continue;
            }
            let center = 0.5 * f64::from(lo + hi);
            let error = s.x + s.v + center;
            if error.abs() > 1. {
                continue;
            }
            if let Some(v) = prior_speed(history, s, b, center) {
                let u = if error != 0. {
                    -error as i16
                } else if v * s.v < 0. {
                    s.v.signum() as i16
                } else {
                    0
                };
                if choice.is_some_and(|prior| prior != u) {
                    mixed = true;
                }
                choice = Some(u);
            }
        }
    });
    if mixed { None } else { choice }
}

// A kick of magnitude two changes the next encoder position by scale
// at half response. Sampling near the middle of a rounding cell helps
// the next encoder reading distinguish either sign from zero. First
// minimize overlap, then trade cell margin against extra travel. Keep
// twelve commands for the return from this temporary waypoint.
fn waypoint(s: State, d: f64, t: usize) -> f64 {
    if s.kick != 0 || t >= DRIVE - 12 {
        return d;
    }
    let mut desired = d;
    let mut best = f64::INFINITY;
    for step in -4..=4 {
        let z = f64::from(step);
        let terminal = (s.x + d + z) * s.scale;
        let phase = (terminal - terminal.round()).abs();
        let overlap = (phase + 0.5 - s.scale).max(0.);
        let cost = 100. * overlap + phase * 0.1 + z.abs() * 0.01;
        if cost < best {
            desired = d + z;
            best = cost;
        }
    }
    desired
}

// Only act uses this tie break. The verifier keeps *all* compatible
// trajectories. Prefer the undisturbed model while it fits, then kicks
// checked by at least one later encoder reading. For an impulse on this
// very tick retain the command parity of the undisturbed trajectory if
// possible. A smaller magnitude breaks ties within each priority.
fn priority(s: State, t: usize) -> (u8, i16) {
    let level = if s.kick == 0 {
        3
    } else if s.impulse < t {
        2
    } else if s.kick % 2 == 0 {
        1
    } else {
        0
    };
    (level, -s.kick.abs())
}

type RankedCommand = ((u8, i16), i16);

// At half response and unit gain, a fractional speed can't become an
// integer again in finitely many ideal steps with integer commands.
pub(super) fn consider(best: &mut Option<RankedCommand>, s: State, t: usize, d: f64, speed: f64) {
    let rank = priority(s, t);
    if best.is_none_or(|(old, _)| rank > old) {
        let next = (waypoint(s, d, t) / 2.)
            .round()
            .clamp(((speed - 8.) / 2.).ceil(), ((speed + 8.) / 2.).floor());
        *best = Some((rank, (2. * next - speed) as i16));
    }
}

pub fn act(history: &[Frame]) -> i16 {
    if history.len() == DRIVE - 7
        && let Some(command) = restore_side(history)
    {
        return command;
    }
    drive(Boundary, history, true)
}

// The input type has a tick for every original frame. Fail closed if the
// record could not have been produced by the declared clock and dropout.
fn clock_ok(history: &[Frame]) -> bool {
    if history.len() != END + 1 || history[0].encoder != 0 {
        return false;
    }
    let Some(delay) = history.iter().position(|f| f.camera.is_some()) else {
        return false;
    };
    if delay > 3 || !matches!(history[delay].camera, Some((0, -157..=-53))) {
        return false;
    }
    let mut gap = 0;
    let mut resumed = false;
    for (t, f) in history.iter().enumerate() {
        let bound = if (1..=DRIVE).contains(&t) { 8 } else { 0 };
        if f.tick != t || !(-bound..=bound).contains(&f.command) {
            return false;
        }
        match f.camera {
            Some((sample, _)) => {
                if t.checked_sub(delay) != Some(sample) {
                    return false;
                }
                resumed |= gap > 0;
            }
            None if t >= delay => {
                gap += 1;
                if t < 16 || resumed || gap > 9 {
                    return false;
                }
            }
            None => {}
        }
    }
    true
}

// The tail is only an observation filter. It cannot change any scored
// position or speed. Readings are cumulative, not per-tick differences.
fn matches_tail(state: State, drag: f64, encoders: &[i16]) -> bool {
    let (mut v, mut acc) = (state.v, state.encoder);
    for &reading in encoders {
        v *= drag;
        acc += state.scale * v;
        if acc.round() != f64::from(reading) {
            return false;
        }
    }
    true
}

/// Only a host with evidence of continuous, undisturbed coasting may supply
/// the consecutive encoder prefix from ticks 43..=48. The goal stays 39..=42.
/// The zero must refer to the same calibration and physical coordinate frame.
/// Project inconsistent evidence to Unknown at the experiment boundary only.
pub fn judge(history: &[Frame], zero: &[i16], coast: &[i16]) -> Result<Verdict, Conflict> {
    review(history, zero, coast, &[])
}

/// Slots 43..=45, in order, truncated to the elapsed time. An absent
/// exposure contributes no constraint. Keep the original 43 frames intact.
pub fn review(
    history: &[Frame],
    zero: &[i16],
    coast: &[i16],
    arrivals: &[Option<(usize, i16)>],
) -> Result<Verdict, Conflict> {
    let mut votes = Consensus::default();
    if !clock_ok(history) || zero.len() > END + 1 || coast.len() > 6 || arrivals.len() > 3 {
        return votes.result();
    }
    let lag = history
        .iter()
        .position(|f| f.camera.is_some())
        .ok_or(Conflict)?;
    for (i, observation) in arrivals.iter().enumerate() {
        if let Some((exposed, _)) = observation
            && (*exposed > END || *exposed + lag != END + 1 + i)
        {
            return Err(Conflict);
        }
    }
    let (mut low, mut high) = (-6, 6);
    for &z in zero {
        if !(-7..=7).contains(&z) {
            return votes.result();
        }
        low = low.max(z - 1);
        high = high.min(z + 1);
        if low > high {
            return votes.result();
        }
    }
    infer(Boundary, history, |s, drag| {
        if votes.result() == Ok(Verdict::Unknown) || !matches_tail(s, drag, coast) {
            return;
        }
        for start in (s.lo - high).max(-150)..=(s.hi - low).min(-60) {
            // s.lo..=s.hi bounds start + bias. Require the SAME integer
            // bias for every zero and every original camera sample.
            let bounded = State {
                lo: s.lo.max(start + low),
                hi: s.hi.min(start + high),
                ..s
            };
            if let Some(hit) =
                station::compatible_finish(history, &[None; 5], bounded, drag, start, arrivals)
            {
                votes.include(if hit { Verdict::Pass } else { Verdict::Fail });
                if votes.result() == Ok(Verdict::Unknown) {
                    return;
                }
            }
        }
    });
    votes.result()
}
