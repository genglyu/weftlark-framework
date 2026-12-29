mod common;
use common::{dimensions, id, setup};
use weftlark::*;

#[derive(Default)]
struct Sink(usize);

impl<S: Storage> Platform<S> for Sink {
    fn try_write(&mut self, w: Write<S>) -> bool {
        assert!(w.values.as_slice().iter().all(|v| *v == 10));
        self.0 += w.values.len();
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}
fn at(ns: u64, error_ns: u64) -> Stamp {
    Stamp {
        clock: id("mono"),
        context: id("M12"),
        sampled_ns: ns,
        error_ns,
    }
}
#[test]
fn cover_preserves_the_earliest_required_sample() {
    assert_eq!(Stamp::cover(&[]), Err(Error::MissingSample));
    assert_eq!(Stamp::cover(&[at(1, 2)]), Err(Error::UnavailableSample));
    assert_eq!(
        Stamp::cover(&[at(MAX_TIME, 1)]),
        Err(Error::UnavailableSample)
    );
    assert_eq!(Stamp::cover(&[at(0, 0), at(1, 0)]), Ok(at(1, 1)));
    assert_eq!(Stamp::cover(&[at(5, 1), at(10, 1)]), Ok(at(7, 4)));
    assert_eq!(
        Stamp::cover(&[
            at(3, 0),
            Stamp {
                clock: id("other"),
                ..at(3, 0)
            }
        ]),
        Err(Error::UntrustedTime)
    );
    assert_eq!(
        Stamp::cover(&[
            at(3, 0),
            Stamp {
                context: id("other"),
                ..at(3, 0)
            }
        ]),
        Err(Error::WrongContext)
    );
    let (mut p, k, g) = setup("pair");
    p.inputs = Axes::from_slice(&[
        p.inputs.as_slice()[0],
        Signal {
            name: id("second"),
            unit: id("bit"),
        },
    ])
    .unwrap();
    let mut lane = Resource::bind(p, Sink::default()).unwrap();
    lane.receive(0, Role::Issuer, k, &Event::Delegate(g))
        .unwrap();
    let sample = Observe {
        stamp: Stamp::cover(&[at(3, 1), at(10, 0)]).unwrap(),
        sample: 1,
        clear: true,
        values: Values::from_slice(&[10, 1]).unwrap(),
    };
    lane.receive(10, Role::Observer, k, &Event::Observe(sample))
        .unwrap();
    let v = Proposal {
        seq: 1,
        sample: 1,
        expires_ns: 14,
        values: Values::from_slice(&[10]).unwrap(),
    };
    assert_eq!(
        lane.receive(10, Role::Provider, k, &Event::Propose(v)),
        Err(Error::StaleSample)
    );
}

#[test]
fn admission_checks_each_capacity_independently() {
    let check = |n, m| dimensions::<Inline<2, 257>>(id("base"), n, m).map(drop);
    assert_eq!(check(2, 257), Ok(()));
    assert_eq!(check(1, 258), Err(Error::Capacity));
    assert_eq!(check(3, 0), Err(Error::Capacity));
    assert!(
        dimensions::<Inline<3, 0>>(id("base"), 3, 0)
            .unwrap()
            .0
            .valid()
    );
}

#[cfg(feature = "alloc")]
#[test]
fn large_asymmetric_groups_preserve_every_value_and_check_the_tail() {
    for (n, m) in [(65_537, 1), (1, 65_537), (513, 0)] {
        let (p, k, g) = dimensions::<Dynamic>(id("test"), n, m).unwrap();
        let mut output = Sink::default();
        let mut gate = Resource::bind(p, &mut output).unwrap();
        let mut send = |e: Event<Dynamic>| gate.receive(1, e.role(), k, &e);
        let mut upper = vec![50; n];
        upper[n - 1] = 101;
        assert_eq!(
            send(Event::Delegate(Grant {
                upper: upper.into(),
                ..g.clone()
            })),
            Err(Error::OutOfScope)
        );
        send(Event::Delegate(g)).unwrap();
        let mut observation = Observe::<Dynamic> {
            stamp: at(1, 0),
            sample: 1,
            clear: true,
            values: vec![1; m + 1].into(),
        };
        assert_eq!(
            send(Event::Observe(observation.clone())),
            Err(Error::InputCount)
        );
        observation.values = vec![1; m].into();
        send(Event::Observe(observation)).unwrap();
        let submit = |values: Vec<i32>| {
            Event::Propose(Proposal {
                seq: 1,
                sample: 1,
                expires_ns: 8,
                values: values.into(),
            })
        };
        let mut values = vec![10; n];
        values[n - 1] = 51;
        assert_eq!(send(submit(values.clone())), Err(Error::OutOfScope));
        values[n - 1] = 21;
        assert_eq!(send(submit(values)), Err(Error::StepLimit));
        assert_eq!(send(submit(vec![10; n + 1])), Err(Error::AxisCount));
        assert_eq!(send(submit(vec![])), Err(Error::InvalidEvent));
        assert_eq!(send(Event::Commit(1)), Err(Error::NoCandidate));
        send(submit(vec![10; n])).unwrap();
        assert_eq!(send(Event::Commit(1)).unwrap().unwrap().values.len(), n);
        assert_eq!(send(Event::Commit(1)), Err(Error::NoCandidate));
        assert_eq!(output.0, n);
    }
}

#[cfg(feature = "alloc")]
#[test]
fn many_resources_compete_for_a_runtime_budget_including_zero() {
    let mut registry = DynamicRegistry::<Sink>::default();
    for i in 0..513 {
        let (p, k, g) = dimensions::<Dynamic>(Id::handle(i), i % 52 + 1, i % 19).unwrap();
        let index = registry.register(p, Sink::default()).unwrap();
        assert_eq!(registry.find(k.resource), Some(i));
        let lane = registry.lane(index).unwrap();
        lane.receive(1, Role::Issuer, k, &Event::Delegate(g))
            .unwrap();
        lane.receive(
            2,
            Role::Provider,
            k,
            &Event::Ask(Ask {
                reason: id("attention"),
                request: 1,
                until_ns: (100 - i % 10) as u64,
            }),
        )
        .unwrap();
    }
    let mut slots = vec![None; 77];
    registry
        .select_into(3, &mut slots, earliest_deadline)
        .unwrap();
    assert_eq!(slots[0].unwrap().key.resource, Id::handle(9));
    assert_eq!(slots[50].unwrap().key.resource, Id::handle(509));
    assert_eq!(slots[51].unwrap().key.resource, Id::handle(8));
    assert!(slots.iter().all(Option::is_some));
    registry
        .select_into(91, &mut [], earliest_deadline)
        .unwrap();
    assert_eq!(
        registry.lane(509).unwrap().status().cause,
        Cause::HelpExpired
    );
    registry
        .select_into(92, &mut slots, earliest_deadline)
        .unwrap();
    assert_eq!(slots[0].unwrap().key.resource, Id::handle(7));
    assert_eq!(
        registry.select_into(MAX_TIME + 1, &mut slots, earliest_deadline),
        Err(Error::InvalidEvent)
    );
    assert!(slots.iter().all(Option::is_none));
}
