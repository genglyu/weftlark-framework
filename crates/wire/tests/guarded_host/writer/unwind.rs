//! A caller can catch an unwinding callback and still hold the attempt.
use super::{
    Bench, Cause, Device, Event, Key, Phase, Platform, Role, Write, WriterError, check, evidence,
    fact, id, json, key, propose, receipt, route,
};
use std::panic::{AssertUnwindSafe, catch_unwind};

#[derive(Default)]
struct InterruptedSink {
    calls: usize,
}

impl Platform for InterruptedSink {
    fn try_write(&mut self, _: Write) -> bool {
        self.calls += 1;
        panic!("device");
    }

    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

fn interrupted(read_clock: impl FnOnce() -> u64, source: &str, expected_calls: usize) {
    let mut bench = Bench::new();
    let pin = bench.pin();
    let mut sink = InterruptedSink::default();
    let mut writer = bench.writer(&mut sink, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    let panic = catch_unwind(AssertUnwindSafe(|| {
        attempt.commit(
            &bench.host,
            &bench.lease,
            check(pin, 100),
            evidence(pin, 100),
            fact,
            read_clock,
        )
    }))
    .unwrap_err();
    assert_eq!(panic.downcast_ref::<&str>(), Some(&source));

    // Retain the conflicting write evidence. Neither callback completed
    // the C3 dispatch, even though the original guard review passed.
    let report = attempt.record(receipt(pin, 105)).unwrap();
    assert_eq!((report.state, report.reason), ("written", "denied"));
    bench.host.tick(110).unwrap();
    assert!(
        attempt
            .watch(
                &bench.host,
                &bench.lease,
                check(pin, 110),
                evidence(pin, 110),
                fact,
            )
            .is_err()
    );
    drop(attempt);
    assert!(writer.endpoint().resource().pending().is_none());
    assert!(writer.start(&mut bench.prepare()).is_err());
    assert_eq!(sink.calls, expected_calls);
}

#[test]
fn a_clock_panic_cannot_promote_a_precheck_to_a_dispatch() {
    interrupted(|| panic!("clock"), "clock", 0);
}

#[test]
fn a_platform_panic_does_not_confirm_a_dispatch_or_start_supervision() {
    interrupted(|| 102, "device", 1);
}

#[test]
fn a_monitor_panic_during_a_tick_blocks_the_next_candidate_in_this_grant() {
    let mut bench = Bench::new();
    let pin = bench.pin();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    assert!(bench.commit(&mut attempt, 100).unwrap().1.is_some());
    assert_eq!(
        attempt.record(receipt(pin, 100)).unwrap().reason,
        "confirmed"
    );
    bench.host.tick(101).unwrap();
    let panic = catch_unwind(AssertUnwindSafe(|| {
        attempt.watch(
            &bench.host,
            &bench.lease,
            check(pin, 101),
            |_| panic!("monitor"),
            fact,
        )
    }))
    .unwrap_err();
    assert_eq!(panic.downcast_ref::<&str>(), Some(&"monitor"));
    drop(attempt);

    // Even after the original tick ends, fresh evidence cannot repair the gap.
    bench.host.tick(103).unwrap();
    writer
        .deliver(route(Role::Provider), key(), &propose(4), || 103)
        .unwrap();
    bench.intent["seq"] = json!(4);
    assert_eq!(
        writer.start(&mut bench.prepare()).err(),
        Some(WriterError::Unresolved)
    );
    assert_eq!(device.calls, 1);
}

struct InterruptedBarrier;

impl Platform for InterruptedBarrier {
    fn try_write(&mut self, _: Write) -> bool {
        true
    }

    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        panic!("barrier");
    }
}

#[test]
fn a_barrier_panic_preserves_the_earliest_revocation_time_for_late_receipts() {
    let mut bench = Bench::new();
    let pin = bench.pin();
    let mut sink = InterruptedBarrier;
    let mut writer = bench.writer(&mut sink, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    let (_, write) = attempt
        .commit(
            &bench.host,
            &bench.lease,
            check(pin, 100),
            evidence(pin, 100),
            fact,
            || 100,
        )
        .unwrap();
    assert_eq!(write.unwrap().starts_ns, 100);
    let panic = catch_unwind(AssertUnwindSafe(|| {
        attempt.deliver(route(Role::Issuer), key(), &Event::Revoke, || 105)
    }))
    .unwrap_err();
    assert_eq!(panic.downcast_ref::<&str>(), Some(&"barrier"));
    assert_eq!(attempt.endpoint().resource().status().cause, Cause::Revoked);
    assert_eq!(
        attempt.record(receipt(pin, 106)),
        Err(WriterError::WrittenAtOrAfterBarrier)
    );
}

#[test]
fn a_barrier_panic_cannot_keep_the_old_installation_live_after_context_change() {
    let mut bench = Bench::new();
    let mut sink = InterruptedBarrier;
    let mut writer = bench.writer(&mut sink, 90);
    let next = id("lab.next");
    let panic = catch_unwind(AssertUnwindSafe(|| {
        writer.deliver(
            route(Role::Platform),
            Key::resource_only(key().resource),
            &Event::Context(next),
            || 101,
        )
    }))
    .unwrap_err();
    assert_eq!(panic.downcast_ref::<&str>(), Some(&"barrier"));
    let endpoint = writer.endpoint();
    assert_eq!(endpoint.resource().profile().context, next);
    assert_eq!(endpoint.resource().status().cause, Cause::ContextChanged);
    assert!(endpoint.draining());
}
