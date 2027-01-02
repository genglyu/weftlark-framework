use weftlark::{Id, MAX_TIME, sensor_view::*};

fn binding() -> Binding {
    Binding {
        run: Id::new("trial").unwrap(),
        view: Id::new("skill").unwrap(),
        epoch: Id::new("e1").unwrap(),
        clock: Id::new("sim").unwrap(),
    }
}

fn channel(i: usize) -> Channel {
    Channel {
        name: Id::handle(i),
        min: -1,
        max: i32::try_from(i).unwrap(),
        required: i != 0,
    }
}

fn plan(channels: &[Channel]) -> Plan<'_> {
    Plan {
        binding: binding(),
        period_ns: 10,
        ttl_ns: 20,
        channels,
    }
}

fn reading(c: Channel) -> Reading {
    Reading {
        name: c.name,
        value: c.required.then_some(c.max),
    }
}

fn frame(seq: u32, sampled_ns: u64, values: &[Reading]) -> Frame<'_> {
    Frame {
        binding: binding(),
        origin: Origin::Measurement,
        seq,
        sampled_ns,
        values,
    }
}

#[test]
fn installation_checks_the_entire_contract_before_the_first_frame() {
    let channels = [channel(0), channel(1), channel(0)];
    let p = plan(&channels[..2]);
    let reject = |p| assert_eq!(View::open(p).err(), Some(Rejection::InvalidView));
    reject(plan(&[]));
    reject(plan(&channels));
    for ns in [0, MAX_TIME + 1] {
        reject(Plan { period_ns: ns, ..p });
        reject(Plan { ttl_ns: ns, ..p });
    }
    let mut unnamed = p;
    unnamed.binding.clock = Id::default();
    reject(unnamed);
}

#[test]
fn long_projection_preserves_absence_and_a_bad_tail_closes_the_whole_stream() {
    let channels: Vec<_> = (0..1025).map(channel).collect();
    let mut values: Vec<_> = channels.iter().copied().map(reading).collect();
    values[1].value = Some(-1);
    let mut view = View::open(plan(&channels)).unwrap();
    let sample = view.accept(0, frame(1, 0, &values)).unwrap();
    assert_eq!((sample.seq, sample.sampled_ns), (1, 0));
    assert_eq!(sample.values().len(), channels.len());
    assert!(sample.values().eq(values.iter().map(|r| r.value)));

    values.last_mut().unwrap().value = None;
    assert_eq!(
        view.accept(10, frame(2, 10, &values)).err(),
        Some(Rejection::InvalidFrame)
    );
    values.last_mut().unwrap().value = Some(1024);
    assert_eq!(
        view.accept(10, frame(2, 10, &values)).err(),
        Some(Rejection::Closed)
    );
}

#[test]
fn matching_readings_cannot_cross_origins_or_receiver_bindings() {
    let channels = [channel(1)];
    let values = channels.map(reading);
    let other = Id::new("other").unwrap();
    let b = binding();
    for (origin, binding) in [
        (Origin::Private, b),
        (Origin::Prediction, b),
        (Origin::Measurement, Binding { run: other, ..b }),
        (Origin::Measurement, Binding { view: other, ..b }),
        (Origin::Measurement, Binding { epoch: other, ..b }),
        (Origin::Measurement, Binding { clock: other, ..b }),
    ] {
        let mut view = View::open(plan(&channels)).unwrap();
        let f = Frame {
            origin,
            binding,
            ..frame(1, 0, &values)
        };
        assert_eq!(view.accept(0, f).err(), Some(Rejection::InvalidFrame));
    }
}

#[test]
fn simultaneous_arrivals_are_valid_but_time_cannot_regress_or_reach_expiry() {
    let channels = [channel(1)];
    let values = channels.map(reading);
    for (seq, sampled, now) in [
        (1, 0, 19),  // replay
        (3, 20, 20), // gap
        (2, 11, 19), // off the sampling grid
        (2, 10, 18), // receiver clock regression
        (2, 10, 30), // exact expiry
    ] {
        let mut view = View::open(plan(&channels)).unwrap();
        view.accept(19, frame(1, 0, &values)).unwrap();
        assert_eq!(
            view.accept(now, frame(seq, sampled, &values)).err(),
            Some(Rejection::InvalidFrame),
            "seq={seq} sampled={sampled} now={now}"
        );
    }
    let mut view = View::open(plan(&channels)).unwrap();
    view.accept(19, frame(1, 0, &values)).unwrap();
    let second = view.accept(19, frame(2, 10, &values)).unwrap();
    assert_eq!((second.seq, second.sampled_ns), (2, 10));
    assert_eq!(
        view.accept(19, frame(3, 20, &values)).err(),
        Some(Rejection::InvalidFrame)
    );
}

#[test]
fn receiver_clock_stops_at_the_last_nanosecond_even_with_ttl_left() {
    let channels = [channel(1)];
    let values = channels.map(reading);
    let p = Plan {
        period_ns: MAX_TIME,
        ..plan(&channels)
    };
    let second = |now| {
        let mut view = View::open(p).unwrap();
        view.accept(0, frame(1, 0, &values)).unwrap();
        view.accept(now, frame(2, MAX_TIME, &values))
            .map(|s| s.sampled_ns)
    };
    assert_eq!(second(MAX_TIME), Ok(MAX_TIME));
    assert_eq!(second(MAX_TIME + 1), Err(Rejection::InvalidFrame));
}
