//! Passive absolute station scale. Inputs and outputs belong to the referee.
//! The verifier receives only the five optional counts, in slots 38..=42.
use crate::sim::Rng;

pub const SEED: u64 = 0xffa18dc78a62e0c5;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Archive,
    Random,
    Last2,
    Last1,
    Drop42,
    Outage,
    Minus1,
    Plus1,
    Minus10,
    Plus10,
}

pub const MODES: [Mode; 10] = [
    Mode::Archive,
    Mode::Random,
    Mode::Last2,
    Mode::Last1,
    Mode::Drop42,
    Mode::Outage,
    Mode::Minus1,
    Mode::Plus1,
    Mode::Minus10,
    Mode::Plus10,
];

pub fn errors(rng: &mut Rng) -> [i16; 5] {
    std::array::from_fn(|_| rng.integer(-1, 1) as i16)
}

impl Mode {
    pub fn label(self) -> &'static str {
        match self {
            Self::Archive => "archive",
            Self::Random => "random",
            Self::Last2 => "last2",
            Self::Last1 => "last1",
            Self::Drop42 => "drop42",
            Self::Outage => "outage",
            Self::Minus1 => "minus1",
            Self::Plus1 => "plus1",
            Self::Minus10 => "minus10",
            Self::Plus10 => "plus10",
        }
    }
    pub fn attempts(self) -> usize {
        match self {
            Self::Archive => 0,
            Self::Last2 => 2,
            Self::Last1 => 1,
            _ => 5,
        }
    }
    pub fn sample(self, x: [f64; 5], errors: [i16; 5]) -> [Option<i16>; 5] {
        std::array::from_fn(|i| {
            if i < 5 - self.attempts()
                || self == Self::Outage
                || (i == 4 && self == Self::Drop42)
                || x[i].abs() > 20.
            {
                return None;
            }
            let error = match self {
                Self::Minus1 => -1,
                Self::Plus1 => 1,
                Self::Minus10 => -10,
                Self::Plus10 => 10,
                _ => errors[i],
            };
            Some((10. * x[i]).round() as i16 + error)
        })
    }
}

#[cfg(test)]
mod tests {
    use super::Mode::*;
    #[test]
    fn range_rounding_and_missing_data() {
        let x = [-20., -0.05, 0.05, 20., 20.000000001];
        let zero = [0; 5];
        assert_eq!(
            Random.sample(x, zero),
            [Some(-200), Some(-1), Some(1), Some(200), None]
        );
        assert_eq!(Minus1.sample(x, zero)[0], Some(-201));
        assert_eq!(Plus1.sample(x, zero)[3], Some(201));
        assert_eq!(Plus10.sample(x, zero)[3], Some(210));
        assert_eq!(Outage.sample(x, zero), [None; 5]);
        assert_eq!(Archive.sample(x, zero), [None; 5]);
        assert_eq!(Outage.attempts(), 5);
        assert_eq!(Archive.attempts(), 0);
    }
    #[test]
    fn limited_slots_preserve_noise_and_timing() {
        let x = [0.; 5];
        let noise = [1, -1, 1, 0, -1];
        assert_eq!(
            Last2.sample(x, noise),
            [None, None, None, Some(0), Some(-1)]
        );
        assert_eq!(Last1.sample(x, noise), [None, None, None, None, Some(-1)]);
        assert_eq!(
            Drop42.sample(x, noise),
            [Some(1), Some(-1), Some(1), Some(0), None]
        );
    }
}
