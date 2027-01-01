//! Black-box lifecycle checks. The service value identifies an in-memory device.
use weftlark_component::{Host, Instance, Outcome, Phase};

fn ready(h: &mut Host<u64>, name: &str, value: u64, deps: &[(&str, &Instance)]) -> Instance {
    let names: Vec<_> = deps.iter().map(|d| d.0).collect();
    let pins: Vec<_> = deps.iter().map(|d| d.1.clone()).collect();
    let i = h.install(name, &names, value).unwrap();
    h.start(&i, &pins).unwrap();
    assert_eq!(h.started(&i, true), Ok(Phase::Ready));
    i
}

fn check(h: &mut Host<u64>, name: &str, value: u64) {
    let i = h.lookup(name).unwrap();
    let call = h.begin(&i).unwrap();
    assert_eq!(h.access(&call), Ok(&value));
    h.finish(&call).unwrap();
}

fn release(h: &mut Host<u64>, i: &Instance, value: u64) {
    let ticket = h.begin_cleanup(i).unwrap();
    assert_eq!(h.cleaning(&ticket), Ok(&value));
    assert_eq!(h.cleaned(&ticket, Outcome::Done), Ok(Some(value)));
}

#[test]
fn thousand_replacements_reject_delayed_work() {
    let mut h = Host::new();
    let mut camera = ready(&mut h, "camera", 0, &[]);
    ready(&mut h, "wheel", 42, &[]);
    for generation in 1..=1000 {
        let old = h.begin(&camera).unwrap();
        h.retire(&camera).unwrap();
        assert!(h.access(&old).is_err());
        assert!(h.begin_cleanup(&camera).is_err());
        h.finish(&old).unwrap();
        let ticket = h.begin_cleanup(&camera).unwrap();
        assert_eq!(h.cleaned(&ticket, Outcome::Done), Ok(Some(generation - 1)));

        let next = ready(&mut h, "camera", generation, &[]);
        let call = h.begin(&next).unwrap();
        assert!(h.begin(&camera).is_err());
        assert!(h.retire(&camera).is_err());
        assert!(h.finish(&old).is_err());
        assert!(h.cleaned(&ticket, Outcome::Done).is_err());
        assert_eq!(h.access(&call), Ok(&generation));
        h.finish(&call).unwrap();
        check(&mut h, "wheel", 42);
        camera = next;
    }
    h.retire(&camera).unwrap();
    release(&mut h, &camera, 1000);
}

#[test]
fn shared_upstream_waits_for_both_branches_and_each_call() {
    let mut h = Host::new();
    let upstream = ready(&mut h, "time", 1, &[]);
    let a = ready(&mut h, "a", 2, &[("time", &upstream)]);
    let b = ready(&mut h, "b", 3, &[("time", &upstream)]);
    let sink = ready(&mut h, "join", 4, &[("a", &a), ("b", &b)]);
    ready(&mut h, "local", 5, &[]);
    let first = h.begin(&sink).unwrap();
    let second = h.begin(&sink).unwrap();
    assert_eq!(h.retire(&upstream).unwrap().len(), 4);
    for i in [&upstream, &a, &b, &sink] {
        assert_eq!(h.phase(i), Ok(Phase::Draining));
        assert!(h.begin(i).is_err());
        assert!(h.begin_cleanup(i).is_err());
    }
    h.finish(&first).unwrap();
    assert!(h.finish(&first).is_err());
    let work = h.outstanding(&sink).unwrap();
    assert_eq!(work.calls.len(), 1);
    assert!(work.calls.contains(&second.identity().1));
    assert!(h.begin_cleanup(&sink).is_err());
    h.finish(&second).unwrap();
    release(&mut h, &sink, 4);
    release(&mut h, &a, 2);
    assert_eq!(h.outstanding(&upstream).unwrap().consumers, [&b]);
    assert!(h.begin_cleanup(&upstream).is_err());
    check(&mut h, "local", 5);
    release(&mut h, &b, 3);
    release(&mut h, &upstream, 1);
}

#[test]
fn unresolved_and_failed_cleanup_hold_the_provider() {
    let mut h = Host::new();
    let provider = ready(&mut h, "eye", 1, &[]);
    let child = ready(&mut h, "view", 2, &[("eye", &provider)]);
    ready(&mut h, "log", 3, &[]);
    h.retire(&provider).unwrap();
    let first = h.begin_cleanup(&child).unwrap();
    assert_eq!(h.cleaned(&first, Outcome::Unknown), Ok(None));
    assert!(h.retire(&child).unwrap().is_empty());
    assert_eq!(h.phase(&child), Ok(Phase::Cleaning));
    assert_eq!(
        h.dependencies(&child).unwrap(),
        std::slice::from_ref(&provider)
    );
    assert!(h.begin_cleanup(&child).is_err());
    assert_eq!(h.cleaned(&first, Outcome::Failed), Ok(None));
    assert_eq!(h.phase(&child), Ok(Phase::Failed));
    assert!(h.retire(&child).unwrap().is_empty());
    assert!(h.lookup("view").is_none());
    assert!(h.install("view", &[], 20).is_err());
    assert!(h.begin_cleanup(&provider).is_err());
    check(&mut h, "log", 3);
    let retry = h.begin_cleanup(&child).unwrap();
    assert!(h.cleaning(&first).is_err());
    assert!(h.cleaned(&first, Outcome::Done).is_err());
    assert_eq!(
        h.outstanding(&child).unwrap().cleanup,
        Some(retry.identity().1)
    );
    assert!(h.begin_cleanup(&provider).is_err());
    assert_eq!(h.cleaned(&retry, Outcome::Done), Ok(Some(2)));
    release(&mut h, &provider, 1);
}

#[test]
fn starting_pins_dependencies_but_unstarted_declarations_do_not() {
    let mut h = Host::new();
    let waiter = h.install("waiter", &["camera"], 1).unwrap();
    assert!(h.select(&waiter).is_err());
    assert!(h.start(&waiter, &[]).is_err());
    let camera = ready(&mut h, "camera", 2, &[]);
    let old = h.select(&waiter).unwrap();
    assert_eq!(old, std::slice::from_ref(&camera));
    assert!(h.outstanding(&camera).unwrap().consumers.is_empty());
    let view = h.install("view", &["camera"], 3).unwrap();
    h.start(&view, std::slice::from_ref(&camera)).unwrap();
    assert!(h.lookup("view").is_none());
    assert_eq!(h.starting(&view), Ok(&3));
    assert_eq!(h.retire(&camera).unwrap().len(), 2);
    assert!(h.starting(&view).is_err());
    assert!(h.outstanding(&view).unwrap().starting);
    assert!(h.begin_cleanup(&view).is_err());
    assert_eq!(h.started(&view, true), Ok(Phase::Draining));
    assert!(h.begin(&view).is_err());
    release(&mut h, &view, 3);
    release(&mut h, &camera, 2);
    let next = ready(&mut h, "camera", 4, &[]);
    assert_eq!(h.phase(&waiter), Ok(Phase::Waiting));
    assert!(h.start(&waiter, &old).is_err());
    let fresh = h.select(&waiter).unwrap();
    assert_eq!(fresh, [next]);
    h.start(&waiter, &fresh).unwrap();
    assert!(h.select(&waiter).is_err());
    assert_eq!(h.started(&waiter, false), Ok(Phase::Draining));
    assert!(h.started(&waiter, true).is_err());
    check(&mut h, "camera", 4);
}

#[test]
fn foreign_host_cannot_settle_identically_named_work() {
    let mut a = Host::new();
    let mut b = Host::new();
    let x = ready(&mut a, "arm", 1, &[]);
    let y = ready(&mut b, "arm", 2, &[]);
    let ca = a.begin(&x).unwrap();
    let cb = b.begin(&y).unwrap();
    assert!(a.access(&cb).is_err());
    assert!(b.finish(&ca).is_err());
    assert!(a.retire(&y).is_err());
    a.finish(&ca).unwrap();
    b.finish(&cb).unwrap();
    a.retire(&x).unwrap();
    b.retire(&y).unwrap();
    let ta = a.begin_cleanup(&x).unwrap();
    let tb = b.begin_cleanup(&y).unwrap();
    assert!(a.cleaned(&tb, Outcome::Done).is_err());
    assert_eq!(a.cleaned(&ta, Outcome::Done), Ok(Some(1)));
    assert_eq!(b.cleaned(&tb, Outcome::Done), Ok(Some(2)));
}

#[test]
fn cycle_and_reversed_pins_leave_no_partial_bindings() {
    let mut h = Host::new();
    let a = h.install("a", &["b", "c"], 1).unwrap();
    let b = h.install("b", &["c"], 2).unwrap();
    assert!(h.install("c", &["a"], 3).is_err());
    let c = ready(&mut h, "c", 3, &[]);
    assert!(h.start(&a, &[b.clone(), c.clone()]).is_err());
    h.start(&b, std::slice::from_ref(&c)).unwrap();
    h.started(&b, true).unwrap();
    assert!(h.start(&a, &[c.clone(), b.clone()]).is_err());
    assert!(h.start(&a, &[b.clone(), b.clone()]).is_err());
    assert_eq!(h.retire(&c).unwrap().len(), 2);
    assert_eq!(h.phase(&a), Ok(Phase::Waiting));
    release(&mut h, &b, 2);
    release(&mut h, &c, 3);
}

#[test]
fn dropping_the_last_receipt_never_discharges_an_obligation() {
    let mut h = Host::new();
    let x = ready(&mut h, "camera", 1, &[]);
    let y = ready(&mut h, "log", 2, &[]);
    drop(h.begin(&x).unwrap());
    h.retire(&x).unwrap();
    assert!(h.begin_cleanup(&x).is_err());
    h.retire(&y).unwrap();
    drop(h.begin_cleanup(&y).unwrap());
    assert!(h.begin_cleanup(&y).is_err());
    assert_eq!(h.instances().count(), 2);
    assert_eq!(h.phase(&x), Ok(Phase::Draining));
    assert_eq!(h.phase(&y), Ok(Phase::Cleaning));
}
