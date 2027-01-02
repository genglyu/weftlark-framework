use weftlark::*;
use weftlark_wire::{
    Names,
    audit::{ExportError, Journal},
};

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}
fn profile() -> Profile<Inline<1, 0>> {
    Profile {
        resource: id("R"),
        profile: id("p"),
        clock: id("clk"),
        frame: id("frame"),
        context: id("bench"),
        epoch: 1,
        floor: 0,
        tick_ns: 1,
        ttl_ns: 2,
        skill: Skill {
            name: id("turn"),
            revision: id("1"),
            mode: id("motion"),
            criterion: id("goal"),
        },
        axes: Axes::from_slice(&[Axis {
            name: id("x"),
            unit: id("mm"),
            min: -1,
            max: 1,
            max_step: 1,
            initial: 0,
        }])
        .unwrap(),
        inputs: Axes::default(),
    }
}

struct Sink;
impl Platform<Inline<1, 0>> for Sink {
    fn try_write(&mut self, _: Write<Inline<1, 0>>) -> bool {
        false
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

#[test]
fn refuse_incomplete_export_without_overwriting_the_prefix() {
    let p = profile();
    let names = Names::default();
    let mut tape = Journal::new(&names, 1);
    {
        let mut r = Resource::bind_with_audit(p, Sink, &mut tape).unwrap();
        for now in 0..3 {
            r.tick(now).unwrap();
        }
    }
    assert_eq!(tape.dropped(), 2);
    assert_eq!(tape.export(), Err(ExportError::Incomplete { dropped: 2 }));
}

#[test]
fn require_a_single_successful_binding() {
    let names = Names::default();
    let mut tape = Journal::new(&names, 1);
    let mut invalid = profile();
    invalid.tick_ns = 0;
    assert!(Resource::bind_with_audit(invalid, Sink, &mut tape).is_err());
    assert_eq!(tape.export(), Err(ExportError::Unbound));
    Resource::bind_with_audit(profile(), Sink, &mut tape).unwrap();
    assert_eq!(tape.export().unwrap().len(), 1);
    Resource::bind_with_audit(profile(), Sink, &mut tape).unwrap();
    assert_eq!(tape.export(), Err(ExportError::Reused));
}

#[test]
fn resolve_handles_in_the_frozen_table_and_keep_actual_role_and_rejection() {
    let mut names = Names::default();
    let long = "downstream.long-resource-name.with-a-very-long-suffix";
    let p = Profile {
        resource: names.intern(long).unwrap(),
        ..profile()
    };
    let empty = Names::default();
    let mut missing = Journal::new(&empty, 2);
    Resource::bind_with_audit(p, Sink, &mut missing).unwrap();
    assert_eq!(missing.export(), Err(ExportError::Unresolved(p.resource)));
    let mut tape = Journal::new(&names, 2);
    {
        let mut r = Resource::bind_with_audit(p, Sink, &mut tape).unwrap();
        let k = Key::resource_only(p.resource);
        assert_eq!(
            r.receive(3, Role::Provider, k, &Event::Tick),
            Err(Error::WrongRole)
        );
        r.tick(4).unwrap();
    }
    let trace = tape.export().unwrap();
    assert_eq!(trace.len(), 3);
    assert_eq!(trace[0].0["resource"], long);
    assert_eq!(trace[1].0["by"], "provider");
    assert_eq!(trace[1].1["code"], "wrong_role");
    assert_eq!(trace[2].0["at_ns"], "4");
    assert!(trace[2].0.get("task").is_none());
}
