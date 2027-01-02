//! Memory-only platform. The controller never receives a reference to Plant.
use crate::{Case, DT, id};
use std::cell::Cell;
use weftlark::*;

#[derive(Default)]
pub(crate) struct Port {
    pulse: Cell<Option<Write>>,
    pub blocked: Cell<bool>,
    pub writes: Cell<u32>,
}

impl Platform for &Port {
    fn try_write(&mut self, w: Write) -> bool {
        if self.blocked.get() || self.pulse.get().is_some() {
            return false;
        }
        self.pulse.set(Some(w));
        self.writes.set(self.writes.get() + 1);
        true
    }

    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        // Do not erase a pulse that was already accepted.
        self.blocked.set(true);
    }
}

pub(crate) struct Plant {
    pub case: Case,
    pub mm: i32,
    pub in_bounds: bool,
    pub motion: Vec<Motion>,
}

#[derive(Debug)]
pub struct Motion {
    pub seq: u32,
    pub end_ns: u64,
    pub mm: i32,
}

impl Plant {
    pub fn encoder(&self) -> i32 {
        use Case::*;
        self.mm
            + if matches!(self.case, Bias | Same | Calibration) {
                5
            } else {
                0
            }
    }

    pub fn observation(&self, sample: u32, now: u64) -> Observe {
        Observe {
            stamp: stamp(now),
            sample,
            clear: !(sample == 4 && matches!(self.case, Case::Recover | Case::Silent)),
            values: crate::one(self.encoder()),
        }
    }

    pub fn advance(&mut self, port: &Port, end: u64) {
        let Some(pulse) = port.pulse.take() else {
            return;
        };
        assert_eq!(pulse.ends_ns, end);
        let dx = pulse.values.as_slice()[0];
        self.mm += match self.case {
            Case::Jam | Case::JamHeld => 0,
            Case::Slip if port.writes.get() == 2 => dx / 2,
            _ => dx,
        };
        // No inertia. Every pulse moves monotonically, so endpoints suffice.
        self.in_bounds &= (0..=60).contains(&self.mm);
        self.motion.push(Motion {
            seq: pulse.seq,
            end_ns: end,
            mm: self.mm,
        });
    }

    pub fn stopped(&self, port: &Port) -> bool {
        port.blocked.get() && port.pulse.get().is_none()
    }
}

pub fn stamp(now: u64) -> Stamp {
    Stamp {
        clock: id("sim"),
        context: id("rail.v1"),
        sampled_ns: now,
        error_ns: 0,
    }
}

pub fn profile() -> Profile {
    Profile {
        resource: id("slide"),
        profile: id("slide.v1"),
        clock: id("sim"),
        frame: id("rail"),
        context: id("rail.v1"),
        epoch: 1,
        floor: 0,
        tick_ns: DT,
        ttl_ns: 2 * DT,
        skill: Skill {
            name: id("position"),
            revision: id("1"),
            mode: id("pulse"),
            criterion: id("within1"),
        },
        axes: Axes::from_slice(&[Axis {
            name: id("travel"),
            unit: id("mm"),
            min: -15,
            max: 15,
            max_step: 10,
            initial: 0,
        }])
        .unwrap(),
        inputs: Axes::from_slice(&[Signal {
            name: id("encoder"),
            unit: id("mm"),
        }])
        .unwrap(),
    }
}
