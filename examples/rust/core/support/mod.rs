//! Fixed synthetic inputs shared by the throughput and periodic probes.
use weftlark::*;
pub type Fixture<const N: usize> = (
    Profile<Inline<N>>,
    Key,
    Grant<Inline<N>>,
    Observe<Inline<N>>,
);

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

pub fn fixture<const WIDTH: usize>(tick_ns: u64, ttl_ns: u64, deadline_ns: u64) -> Fixture<WIDTH> {
    let n = WIDTH;
    let skill = Skill {
        name: id("track"),
        revision: id("1"),
        mode: id("position"),
        criterion: id("target.1"),
    };
    let k = Key {
        resource: id("arm"),
        task: id("example"),
        generation: 1,
    };
    let mut axes = [Axis::default(); WIDTH];
    for (i, axis) in axes[..n].iter_mut().enumerate() {
        *axis = Axis {
            name: id(&format!("q{i}")),
            unit: id("mrad"),
            min: -1000,
            max: 1000,
            max_step: 2,
            initial: 0,
        };
    }
    let p = Profile {
        resource: k.resource,
        profile: id("bench"),
        clock: id("mono"),
        frame: id("palm"),
        context: id("v1"),
        epoch: 1,
        floor: 0,
        skill,
        tick_ns,
        ttl_ns,
        axes: Axes::from_slice(&axes[..n]).unwrap(),
        inputs: Axes::collect(axes[..n].iter().map(|a| Signal {
            name: a.name,
            unit: a.unit,
        }))
        .unwrap(),
    };
    let g = Grant {
        profile: p.profile,
        epoch: 1,
        context: p.context,
        skill,
        goal: id("hold"),
        deadline_ns,
        lower: Values::from_slice(&[-100; WIDTH][..n]).unwrap(),
        upper: Values::from_slice(&[100; WIDTH][..n]).unwrap(),
    };
    let o = Observe {
        stamp: Stamp {
            clock: p.clock,
            context: p.context,
            sampled_ns: 0,
            error_ns: 0,
        },
        sample: 0,
        clear: true,
        values: Values::from_slice(&[0; WIDTH][..n]).unwrap(),
    };

    (p, k, g, o)
}
