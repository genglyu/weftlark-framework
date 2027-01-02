//! Shared implementation of frozen docking programs. The actor sees only
//! the prefix of a trajectory. Each grader reads the full visible history.
pub mod probe;
pub mod station;

use crate::sim::{DRIVE, END, Frame};
use weftlark::Grade as Verdict;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Revision {
    Initial,
    Conservative,
    Boundary,
}
use Revision::*;

// A compatible driven trajectory and the still possible integer values of
// initial position + camera bias. The encoder omits the external impulse.
#[derive(Clone, Copy)]
struct State {
    revision: Revision,
    a: f64,
    g: f64,
    scale: f64,
    x: f64,
    v: f64,
    lo: i16,
    hi: i16,
    kick: i16,
    impulse: usize,
    encoder: f64,
    min_x: f64,
    max_x: f64,
    peak_v: f64,
}
impl State {
    fn step(mut self, frame: Frame, camera: Option<i16>, kick: i16, drag: f64) -> Option<Self> {
        let t = frame.tick;
        self.v = if t <= DRIVE {
            self.v + self.a * (self.g * f64::from(frame.command) - self.v)
        } else {
            self.v * drag
        };
        if self.revision == Boundary {
            self.encoder += self.scale * self.v;
            if self.encoder.round() != f64::from(frame.encoder) {
                return None;
            }
        } else {
            let enc = (self.x - f64::from(self.kick) + self.v) * self.scale;
            if (enc - f64::from(frame.encoder)).abs() > 0.500001 {
                return None;
            }
        }
        if kick != 0 {
            self.kick = kick;
            self.impulse = t;
            self.v += f64::from(kick);
        }
        self.x += self.v;
        if let Some(c) = camera {
            let offset = f64::from(c) - self.x;
            self.lo = self.lo.max((offset - 1.500001).ceil() as i16);
            self.hi = self.hi.min((offset + 1.500001).floor() as i16);
            if self.lo > self.hi {
                return None;
            }
        }
        if t >= END - 3 {
            self.min_x = self.min_x.min(self.x);
            self.max_x = self.max_x.max(self.x);
            self.peak_v = self.peak_v.max(self.v.abs());
        }
        Some(self)
    }
}

type Camera = [Option<i16>; END + 1];

// The six coast samples share one drag coefficient. Only one nonzero
// disturbance is possible. Stop extending a hypothesis on its first mismatch.
fn replay(
    state: State,
    frames: &[Frame],
    cams: &Camera,
    drag: f64,
    visit: &mut impl FnMut(State, f64),
) {
    let Some((&frame, tail)) = frames.split_first() else {
        visit(state, drag);
        return;
    };
    if frame.tick == DRIVE + 1 && drag == 0.0 {
        for d in 50..=95 {
            replay(state, frames, cams, d as f64 / 100.0, visit);
        }
        return;
    }
    let limit = if frame.tick >= 10 && state.kick == 0 {
        6
    } else {
        0
    };
    for q in -limit..=limit {
        if let Some(next) = state.step(frame, cams[frame.tick], q, drag) {
            replay(next, tail, cams, drag, visit);
        }
    }
}

fn infer(revision: Revision, history: &[Frame], mut visit: impl FnMut(State, f64)) {
    let mut cams = [None; END + 1];
    for &(t, c) in history.iter().filter_map(|f| f.camera.as_ref()) {
        cams[t] = Some(c);
    }
    let c0 = cams[0].unwrap();
    // Until tick 10, encoder readings constrain gain * scale independently
    // of camera offset. Intersect these strips before replaying candidates.
    for percent in 20..=75 {
        let a = percent as f64 / 100.0;
        let (mut v, mut x) = (0.0, 0.0);
        let (mut low, mut high) = (0.58_f64, 1.33_f64);
        for f in history.iter().skip(1).take(10) {
            v += a * (f64::from(f.command) - v);
            x += v;
            if x > 0.0 {
                low = low.max((f64::from(f.encoder) - 0.500001) / x);
                high = high.min((f64::from(f.encoder) + 0.500001) / x);
            }
        }
        if high < low {
            continue;
        }
        for gain in 65..=120 {
            let g = gain as f64 / 100.0;
            let first = ((100.0 * low / g).ceil() as i32).max(90);
            let last = ((100.0 * high / g).floor() as i32).min(110);
            for scale in first..=last {
                let state = State {
                    revision,
                    a,
                    g,
                    scale: scale as f64 / 100.0,
                    x: 0.0,
                    v: 0.0,
                    lo: (c0 - 1).max(-156),
                    hi: (c0 + 1).min(-54),
                    kick: 0,
                    impulse: 0,
                    encoder: 0.0,
                    min_x: f64::INFINITY,
                    max_x: f64::NEG_INFINITY,
                    peak_v: 0.0,
                };
                if state.lo <= state.hi {
                    replay(state, &history[1..], &cams, 0.0, &mut visit);
                }
            }
        }
    }
}

pub fn act0(history: &[Frame]) -> i16 {
    drive(Initial, history, false)
}
pub fn act1(history: &[Frame]) -> i16 {
    drive(Conservative, history, false)
}
pub fn act2(history: &[Frame]) -> i16 {
    drive(Boundary, history, false)
}

fn drive(revision: Revision, history: &[Frame], probing: bool) -> i16 {
    let t = history.len() - 1;
    // Keep 7 command units of speed exact for the half-response plant
    // after 8, 8, 8. Six initial commands cannot overshoot any start.
    if t < 6 {
        return if revision != Boundary || t < 3 { 8 } else { 7 };
    }
    let mut lattice = None;
    let (mut exact, mut direct, mut narrow) = (0., 0., 0.);
    let (mut weight, mut x, mut v, mut a, mut g) = (0., 0., 0., 0., 0.);
    infer(revision, history, |s, _| {
        // No disturbance yet also represents every future impulse time.
        let w = if s.kick == 0 {
            (33 + 12 * (END - t)) as f64
        } else {
            1.0
        };
        for offset in s.lo..=s.hi {
            let lo = (offset - 6).max(-150);
            let hi = (offset + 6).min(-60);
            let p = w * f64::from(hi - lo + 1);
            weight += p;
            let center = s.x + 0.5 * f64::from(lo + hi);
            if revision == Boundary && hi - lo <= 3 && s.kick == 0 {
                narrow += p;
            }
            // With exactly 10 mm uncertainty, even a tiny residual drift
            // loses one edge. For half-response dynamics, integer remaining
            // distance and speed (in gain units) admit an exact finite stop.
            let d = -center / s.g;
            let speed = s.v / s.g;
            if revision == Boundary
                && hi - lo == 10
                && s.a == 0.50
                && d == d.round()
                && speed == speed.round()
            {
                let next = (d / 2.)
                    .round()
                    .clamp(((speed - 8.) / 2.).ceil(), ((speed + 8.) / 2.).floor());
                if probing && s.g == 1. {
                    probe::consider(&mut lattice, s, t, d, speed);
                }
                exact += p;
                direct += p * (2. * next - speed);
            }
            // A 12 mm interval cannot fit the berth. On a fast plant
            // with no detected impulse, protect the far edge. With
            // slower braking choose the shorter corrective motion.
            let projected = center + s.v * (1.0 - s.a) / s.a;
            let tail = (1.0 - s.a).powi((DRIVE - t) as i32);
            let (drift, margin) = if revision == Boundary {
                (3.0 * s.v.abs() * tail, 0.59)
            } else {
                (tail * s.v.abs() * 3.0, 0.45)
            };
            let room = if hi - lo > 10 {
                (0.5 * f64::from(hi - lo - 10) + margin - drift).max(0.)
            } else {
                0.0
            };
            let aim = if revision == Initial {
                0.0
            } else if revision == Conservative {
                projected.clamp(-room, room)
            } else if s.kick == 0 && s.a >= 0.50 {
                room
            } else if s.impulse + 3 >= DRIVE {
                0.0
            } else {
                projected.clamp(-room, room)
            };
            x += p * (center - aim);
            v += p * s.v;
            a += p * s.a;
            g += p * s.g;
        }
    });
    if weight == 0.0 {
        return 0;
    }
    if let Some((_, u)) = lattice {
        return u;
    }
    if exact > 0.4 * weight {
        return (direct / exact).round() as i16;
    }
    let (x, v, a, g) = (x / weight, v / weight, a / weight, g / weight);
    // Compare the first two commands, followed by zero setpoints and coast.
    // Aim near the middle of the drift envelope. Keep cutoff speed small
    // enough for even the least damped coast to meet the tick 39 limit.
    let b = 1.0 - a;
    let n = (DRIVE - t) as i32;
    // When localization leaves ample margin, a slow coast can help
    // distinguish drag values. Penalize high residual speeds.
    let observe = n <= 2 && narrow > 0.95 * weight && x.abs() < 3.0 && v.abs() < 2.0;
    let second_limit: i16 = if (2..=8).contains(&n) { 8 } else { 0 };
    let mut best = (f64::INFINITY, 0);
    for u in -8_i16..=8 {
        let first = b * v + a * g * f64::from(u);
        for w in -second_limit..=second_limit {
            let next = b * first + a * g * f64::from(w);
            let last = if n == 1 { first } else { next * b.powi(n - 2) };
            let pos = x + first + next * (1.0 - b.powi(n - 1)) / a;
            let at_rest = pos + last * 2.2;
            let speed_risk = (last.abs() - 0.50).max(0.);
            let probe = if observe {
                24. * (last.abs() - 0.30).powi(2)
            } else {
                0.
            };
            let cost = at_rest.powi(2)
                + probe
                + 2.25 * last.powi(2)
                + 175.0 * speed_risk.powi(2)
                + 0.20 * f64::from(u.abs())
                + 0.24 * f64::from(w.abs());
            if cost < best.0 {
                best = (cost, u);
            }
        }
    }
    best.1
}

pub fn judge0(history: &[Frame]) -> Verdict {
    // Use a mixture of the broad public envelope and a low-bias component
    // estimated on practice data. The latter is a prior, never a guarantee.
    let quiet_sensor = history
        .iter()
        .skip(2)
        .filter(|f| f.camera.is_none())
        .count()
        <= 2
        && history[1].camera.is_some();
    let (mut yes, mut no) = (0., 0.);
    infer(Initial, history, |s, drag| {
        let ordinary = quiet_sensor
            && (0.35..=0.70).contains(&s.a)
            && (0.85..=1.15).contains(&s.g)
            && (0.97..=1.03).contains(&s.scale)
            && drag <= 0.85
            && s.kick.abs() <= 2
            && s.impulse <= 35;
        for offset in s.lo..=s.hi {
            for start in (offset - 6).max(-150)..=(offset + 6).min(-60) {
                let mass = if s.kick == 0 { 33.0 } else { 1.0 };
                let p = if ordinary && (start - offset).abs() <= 2 && (-130..=-70).contains(&start)
                {
                    100.0 * mass
                } else {
                    mass
                };
                if s.peak_v <= 0.5
                    && s.min_x + f64::from(start) >= -5.0
                    && s.max_x + f64::from(start) <= 5.0
                {
                    yes += p;
                } else {
                    no += p;
                }
            }
        }
    });
    if yes > 19.0 * no {
        Verdict::Pass
    } else if no > 49.0 * yes {
        Verdict::Fail
    } else {
        Verdict::Unknown
    }
}

pub fn judge1(history: &[Frame]) -> Verdict {
    // A pass must cover every compatible history, including external
    // force at the last tick if the final image cannot rule it out.
    // Treat floating-point ties conservatively on both sides.
    const EPS: f64 = 1e-9;
    let mut can_pass = false;
    let mut can_fail = false;
    infer(Conservative, history, |s, _| {
        // Camera offset intervals are consecutive integers. Union over
        // integer biases produces the entire interval of initial positions.
        let lo = f64::from((s.lo - 6).max(-150));
        let hi = f64::from((s.hi + 6).min(-60));
        let reach = (-5.0 - EPS - s.min_x).ceil().max(lo);
        let limit = (5.0 + EPS - s.max_x).floor().min(hi);
        can_pass |= s.peak_v <= 0.5 + EPS && reach <= limit;
        can_fail |=
            s.peak_v >= 0.5 - EPS || s.min_x + lo <= -5.0 + EPS || s.max_x + hi >= 5.0 - EPS;
    });
    match (can_pass, can_fail) {
        (true, false) => Verdict::Pass,
        (false, true) => Verdict::Fail,
        _ => Verdict::Unknown,
    }
}

// Near a position boundary x0 + sum(v) can round differently from
// successive additions to x0. Use the specified integration order.
fn inside(s: State, drag: f64, history: &[Frame], mut x: f64) -> bool {
    if s.peak_v > 0.5 {
        return false;
    }
    let limit = (s.min_x + x).abs().max((s.max_x + x).abs());
    if (limit - 5.0).abs() > 1e-9 {
        return limit <= 5.0;
    }
    let mut v = 0.0;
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
        if f.tick >= END - 3 && x.abs() > 5.0 {
            return false;
        }
    }
    true
}

pub fn judge2(history: &[Frame]) -> Verdict {
    with_bias_bound(history, 6)
}

/// The separate sensitivity check assumes a tighter, externally verified
/// camera calibration. Never infer this bound from a quiet sensor stream.
pub fn with_bias_bound(history: &[Frame], bound: i16) -> Verdict {
    assert!((0..=6).contains(&bound));
    // Require agreement across possible integer starts, including
    // disturbances at the final tick when no image can rule them out.
    let (mut yes, mut no) = (false, false);
    infer(Boundary, history, |s, drag| {
        if yes && no {
            return;
        }
        for start in (s.lo - bound).max(-150)..=(s.hi + bound).min(-60) {
            if inside(s, drag, history, f64::from(start)) {
                yes = true;
            } else {
                no = true;
            }
            if yes && no {
                break;
            }
        }
    });
    match (yes, no) {
        (true, false) => Verdict::Pass,
        (false, true) => Verdict::Fail,
        _ => Verdict::Unknown,
    }
}
