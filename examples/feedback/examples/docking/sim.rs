//! Discrete, single-axis docking. The actor sees only Frame.
//! Position is mm, velocity mm per 50 ms tick. Independent scoring uses
//! unrounded position AND velocity throughout ticks 39 through 42.
pub const DRIVE: usize = 36;
pub const END: usize = 42;
#[derive(Clone, Copy, Debug, Eq, PartialEq, Hash)]
pub struct Frame {
    pub tick: usize,
    pub camera: Option<(usize, i16)>, // sample tick, measured position in mm
    pub encoder: i16,                 // cumulative displacement in mm
    pub command: i16,                 // command applied on the way here, 0 at start
}

pub type Scene = [i32; 12];
const LOW: Scene = [-150, 20, 65, 50, -6, 90, 0, 16, 0, 10, -6, 1];
const HIGH: Scene = [-60, 75, 120, 95, 6, 110, 3, 42, 9, 42, 6, 10_000_000];

pub(super) fn admissible(s: Scene) -> bool {
    s.into_iter()
        .enumerate()
        .all(|(i, v)| (LOW[i]..=HIGH[i]).contains(&v))
}

pub fn parse(row: &str) -> Scene {
    let mut fields = row.split(',');
    let scene = std::array::from_fn(|i| {
        let value: i32 = fields
            .next()
            .expect("missing field")
            .parse()
            .expect("integer");
        assert!(
            (LOW[i]..=HIGH[i]).contains(&value),
            "field {i} out of bounds"
        );
        value
    });
    assert!(fields.next().is_none(), "extra field");
    scene
}

pub struct Rng(pub u64);
impl Rng {
    // SplitMix64, one draw per column or sampled frame.
    pub fn integer(&mut self, low: i32, high: i32) -> i32 {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        low + ((z ^ (z >> 31)) % (high - low + 1) as u64) as i32
    }
}

pub struct Trial {
    // For the simulated station sensor only. Never pass this to a policy.
    pub station_positions: [f64; 5],
    pub frames: Vec<Frame>,
    pub max_x: f64,
    pub max_v: f64,
    pub effort: i32,
    pub last_drive: usize,
    pub final_x: f64,
    pub final_v: f64,
    final_encoder: f64,
    // Already exposed. The host reveals each slot only on its arrival tick.
    pub in_flight: [Option<(usize, i16)>; 3],
}

impl Trial {
    pub fn success(&self) -> bool {
        self.max_x <= 5.0 && self.max_v <= 0.5
    }

    /// A conditional extension of the observation period. Continued coast,
    /// same counter and no further disturbance. Do not extend the goal interval.
    pub fn coast(&self, scene: Scene) -> [i16; 6] {
        let [drag, scale] = [scene[3], scene[5]].map(|p| f64::from(p) / 100.0);
        let (mut v, mut encoder) = (self.final_v, self.final_encoder);
        std::array::from_fn(|_| {
            v *= drag;
            encoder += scale * v;
            encoder.round() as i16
        })
    }
}

pub fn run(scene: Scene, act: impl Fn(&[Frame]) -> i16) -> Trial {
    let [
        start,
        alpha,
        gain,
        drag,
        bias,
        scale,
        delay,
        blackout,
        length,
        impulse,
        kick,
        seed,
    ] = scene;
    let [alpha, gain, drag, scale] = [alpha, gain, drag, scale].map(|p| f64::from(p) / 100.0);
    let (mut x, mut v, mut encoder) = (f64::from(start), 0.0_f64, 0.0_f64);
    let (mut max_x, mut max_v) = (0.0_f64, 0.0_f64);
    let (mut effort, mut last_drive) = (0, 0);
    let mut frames = Vec::with_capacity(END + 1);
    let mut station_positions = [0.0; 5];
    let mut samples = [0_i16; END + 1];
    let mut noise = Rng(seed as u64);
    for tick in 0..=END {
        let mut command = 0;
        if (1..=DRIVE).contains(&tick) {
            command = act(&frames).clamp(-8, 8);
            effort += i32::from(command.abs());
            if command != 0 {
                last_drive = tick;
            }
            v += alpha * (gain * f64::from(command) - v);
        } else if tick > DRIVE {
            v *= drag;
        }
        encoder += scale * v;
        if tick == impulse as usize {
            v += f64::from(kick);
        }
        x += v;
        // Post-motion phase, including any impulse AFTER encoder integration.
        if tick >= END - 4 {
            station_positions[tick - (END - 4)] = x;
        }
        if tick >= 39 {
            max_x = max_x.max(x.abs());
            max_v = max_v.max(v.abs());
        }
        samples[tick] = (x + f64::from(bias)).round() as i16 + noise.integer(-1, 1) as i16;
        let camera = tick
            .checked_sub(delay as usize)
            .filter(|_| !(blackout..blackout + length).contains(&(tick as i32)))
            .map(|s| (s, samples[s]));
        frames.push(Frame {
            tick,
            camera,
            encoder: encoder.round() as i16,
            command,
        });
    }
    let in_flight = std::array::from_fn(|i| {
        let arrival = END + 1 + i;
        let sample = arrival - delay as usize;
        (sample <= END && !(blackout..blackout + length).contains(&(arrival as i32)))
            .then(|| (sample, samples[sample]))
    });
    Trial {
        in_flight,
        station_positions,
        frames,
        max_x,
        max_v,
        effort,
        last_drive,
        final_x: x,
        final_v: v,
        final_encoder: encoder,
    }
}

const RANGES: [(Scene, Scene); 3] = [
    (
        [-130, 35, 85, 50, -2, 97, 0, 16, 0, 10, -2, 1],
        [-70, 70, 115, 85, 2, 103, 1, 42, 2, 35, 2, 10_000_000],
    ),
    (
        [-150, 20, 65, 55, -6, 90, 0, 27, 0, 22, -6, 1],
        [-60, 75, 120, 95, 6, 110, 3, 42, 9, 42, 6, 10_000_000],
    ),
    (
        [-150, 20, 65, 82, -6, 90, 1, 34, 4, 35, -6, 1],
        [-60, 35, 120, 95, 6, 110, 3, 39, 9, 42, 6, 10_000_000],
    ),
];

pub fn benchmark(holdout: bool) -> Vec<Scene> {
    let (families, n, seed) = if holdout {
        (3, 1024, 0x2d3de870144af21b)
    } else {
        (2, 256, 0x205846a)
    };
    generate(families, n, seed)
}

pub fn fresh() -> Vec<Scene> {
    generate(3, 1024, 0xef73_95d5_b729_ff6c)
}

pub fn native() -> Vec<Scene> {
    generate(3, 1024, 0x6ceb_b313_ab2e_5180)
}

/// Post-study sensitivity test of the specific conditions targeted by the
/// new approach. Keep all starts, including any that retained old commands.
pub fn focused() -> Vec<Scene> {
    let mut scenes = generate(3, 1024, 0xeb49_8075_c142_1997);
    for (i, s) in scenes.iter_mut().enumerate() {
        let (base, apparent) = if i % 2 == 0 { (-150, -146) } else { (-70, -64) };
        s[0] = base + (s[0] + 150) % 11;
        s[4] = apparent - s[0];
        s[1] = 50;
        s[2] = 100;
        s[9] = 10 + (i % 33) as i32;
        s[10] = -6 + (i / 33 % 13) as i32;
    }
    scenes
}

fn generate(families: usize, n: usize, seed: u64) -> Vec<Scene> {
    let mut rng = Rng(seed);
    let mut scenes = Vec::with_capacity(families * n);
    for (low, high) in RANGES.iter().take(families) {
        for _ in 0..n {
            scenes.push(std::array::from_fn(|i| rng.integer(low[i], high[i])));
        }
    }
    scenes
}

/// Look for an actual counterexample, comparing full traces, not just x+b.
/// Replay the original commands. If all prefixes match, a fixed actor
/// necessarily issued those same commands. No replay is a new trial.
pub fn witnesses(scene: Scene, actual: &Trial, normal: bool) -> (bool, bool) {
    let mut anywhere = false;
    for bias in -6..=6 {
        let mut other = scene;
        other[0] += scene[4] - bias;
        other[4] = bias;
        if other == scene || !(-150..=-60).contains(&other[0]) {
            continue;
        }
        let trial = run(other, |history| actual.frames[history.len()].command);
        if trial.success() != actual.success() && trial.frames == actual.frames {
            anywhere = true;
            if !normal || ((-130..=-70).contains(&other[0]) && bias.abs() <= 2) {
                return (true, true);
            }
        }
    }
    (anywhere, false)
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOMINAL: Scene = [-90, 50, 100, 50, 0, 100, 1, 30, 2, 42, 0, 222];

    fn fixture(history: &[Frame]) -> i16 {
        assert!((1..=DRIVE).contains(&history.len()));
        assert_eq!(history.last().unwrap().tick + 1, history.len());
        if history.len() <= 15 { 6 } else { 0 }
    }

    #[test]
    fn latency_dropout_and_coast() {
        let t = run(NOMINAL, fixture);
        assert_eq!(t.frames.len(), END + 1);
        for f in &t.frames {
            let sample = f.camera.map(|(s, _)| s);
            assert_eq!(
                sample,
                if matches!(f.tick, 0 | 30 | 31) {
                    None
                } else {
                    Some(f.tick - 1)
                }
            );
        }
        assert_eq!(t.frames[1].encoder, 3);
        assert!(t.frames[DRIVE + 1..].iter().all(|f| f.command == 0));
        assert_eq!((t.effort, t.last_drive), (90, 15));
        assert!(t.success());
        let clipped = run(NOMINAL, |_| i16::MIN);
        assert_eq!(clipped.effort, 8 * DRIVE as i32);
    }

    #[test]
    fn observable_trace_does_not_determine_truth() {
        let mut shifted = NOMINAL;
        shifted[10] = 1;
        let a = run(NOMINAL, fixture);
        let b = run(shifted, fixture);
        assert!(a.success());
        assert!(!b.success());
        for (x, y) in a.frames.iter().zip(b.frames) {
            assert_eq!(
                (x.tick, x.command, x.encoder, x.camera),
                (y.tick, y.command, y.encoder, y.camera)
            );
        }
    }

    #[test]
    fn check_every_frame_in_the_window() {
        let mut early = NOMINAL;
        early[9] = 39;
        early[10] = 1;
        let t = run(early, fixture);
        assert!(t.max_x <= 5.0 && t.max_v > 0.5 && t.final_v.abs() < 0.5);
        assert!(!t.success());
    }

    #[test]
    fn inclusive_tolerances() {
        let mut t = run(NOMINAL, fixture);
        t.max_x = 5.0;
        t.max_v = 0.5;
        assert!(t.success());
        t.max_x = 5.000001;
        assert!(!t.success());
    }

    #[test]
    fn reject_invalid_scenes() {
        let valid = NOMINAL.map(|v| v.to_string()).join(",");
        assert_eq!(parse(&valid), NOMINAL);
        for bad in [
            &valid[..valid.len() - 4],
            &format!("{valid},2"),
            &valid.replace("-90,", "-60.2,"),
            &valid.replace("-90,", "-59,"),
        ] {
            assert!(std::panic::catch_unwind(|| parse(bad)).is_err());
        }
    }
}
