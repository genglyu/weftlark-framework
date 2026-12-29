use weftlark::*;

pub fn id(x: &str) -> Id {
    Id::new(x).unwrap()
}
pub fn setup(name: &str) -> (Profile, Key, Grant) {
    dimensions::<Inline>(id(name), 1, 1).unwrap()
}

pub fn dimensions<S: Storage>(name: Id, n: usize, m: usize) -> Check<(Profile<S>, Key, Grant<S>)> {
    let axis = Axis {
        name: id("forward"),
        unit: id("mm_s"),
        min: -100,
        max: 100,
        max_step: 20,
        initial: 0,
    };
    let skill = Skill {
        name: id("dock"),
        revision: id("1"),
        mode: id("velocity"),
        criterion: id("station.1"),
    };
    let p = Profile::<S> {
        resource: name,
        profile: id("base.1"),
        clock: id("mono"),
        frame: id("body"),
        context: id("M12"),
        epoch: 3,
        floor: 6,
        skill,
        tick_ns: 2,
        ttl_ns: 10,
        axes: S::Array::collect((0..n).map(|i| {
            if i == 0 {
                axis
            } else {
                Axis {
                    name: Id::handle(i),
                    ..axis
                }
            }
        }))?,
        inputs: S::Inputs::collect((0..m).map(|i| Signal {
            name: if i == 0 {
                id("measurement")
            } else {
                Id::handle(i)
            },
            unit: id("mm_s"),
        }))?,
    };
    let k = Key {
        resource: p.resource,
        task: id("T1"),
        generation: 7,
    };
    let g = Grant::<S> {
        profile: p.profile,
        epoch: p.epoch,
        context: p.context,
        skill,
        goal: id("K"),
        deadline_ns: 120,
        lower: S::Array::collect((0..n).map(|_| -50))?,
        upper: S::Array::collect((0..n).map(|_| 50))?,
    };
    Ok((p, k, g))
}
