use weftlark::*;

pub fn id(x: &str) -> Id {
    Id::new(x).unwrap()
}
pub fn setup(name: &str) -> (Profile, Key, Grant) {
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
    let p = Profile {
        resource: id(name),
        profile: id("base.1"),
        clock: id("mono"),
        frame: id("body"),
        context: id("M12"),
        epoch: 3,
        floor: 6,
        skill,
        tick_ns: 2,
        ttl_ns: 10,
        axes: Axes::from_slice(&[axis]).unwrap(),
    };
    let k = Key {
        resource: p.resource,
        task: id("T1"),
        generation: 7,
    };
    let g = Grant {
        profile: p.profile,
        epoch: p.epoch,
        context: p.context,
        skill,
        goal: id("K"),
        deadline_ns: 120,
        lower: Values::from_slice(&[-50]).unwrap(),
        upper: Values::from_slice(&[50]).unwrap(),
    };
    (p, k, g)
}
