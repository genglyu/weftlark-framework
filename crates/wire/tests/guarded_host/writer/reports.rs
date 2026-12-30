//! A second report may contradict a completed C4 exit even before its barrier.
use super::{Bench, Device, Event, Phase, Refusal, effect, key, receipt, route};

fn conflicting_report(first_write: Option<u64>, cleared: u64, late_write: u64) {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    let pin = bench.pin();
    let (_, dispatch) = bench.commit(&mut attempt, 100).unwrap();
    assert_eq!(dispatch.unwrap().ends_ns, 103);
    let first = attempt
        .record(first_write.and_then(|w| receipt(pin, w)))
        .unwrap();
    assert_eq!(
        first.reason,
        if first_write.is_some() {
            "confirmed"
        } else {
            "unobserved"
        }
    );

    // The independent proof arrives after Finish at the same timestamp.
    for event in [Event::Finish, effect(1, cleared, 0), Event::Exit(1)] {
        attempt
            .deliver(route(event.role()), key(), &event, || cleared)
            .unwrap();
    }
    assert_eq!(attempt.endpoint().resource().status().phase, Phase::Closed);
    assert!(!bench.host.isolated("hand.left"));

    // The second timestamp is before the barrier, but its tick straddles it.
    assert!(late_write < cleared && cleared < late_write + 3);
    let report = attempt.record(receipt(pin, late_write)).unwrap();
    assert_eq!(report.state, "written");
    drop(attempt);
    assert!(writer.isolated());
    assert!(bench.host.isolated("hand.left"));
    assert!(!bench.host.isolated("hand.right"));
    bench.host.tick(cleared + 1).unwrap();
    assert_eq!(
        bench.host.access(&mut bench.lease, cleared + 1, |_, _| ()),
        Err(Refusal::Isolated)
    );
    assert_eq!(device.calls, 1);
}

#[test]
fn late_write_outside_the_dispatch_bound_contradicts_exit_after_an_unknown_report() {
    // U + tick = 117 justified clearing at 125. The late report instead ends at 127.
    conflicting_report(None, 125, 124);
}

#[test]
fn a_revised_write_time_can_invalidate_exit_even_inside_the_dispatch_bound() {
    // Initial w + tick = 103. Both write times are within [100, 114].
    conflicting_report(Some(100), 103, 102);
}
