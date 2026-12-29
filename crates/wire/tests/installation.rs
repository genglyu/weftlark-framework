use serde_json::{Value, json};
use weftlark::*;
use weftlark_wire::{
    decode::{Packet, decode},
    lock::{self, Failure},
};

fn sample() -> Value {
    let mut data: Value =
        serde_json::from_str(include_str!("../../../protocol/lock-cases.json")).unwrap();
    data["sample"].take()
}

#[derive(Default)]
struct Mock(Vec<Write<Dynamic>>);
impl Platform<Dynamic> for Mock {
    fn try_write(&mut self, w: Write<Dynamic>) -> bool {
        self.0.push(w);
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

fn route(i: &Installation<Dynamic>, by: Role, source: Source) -> Route {
    Route {
        binding_id: i.binding_id,
        origin: Origin {
            world: i.scope.world(),
            run: i.scope.run(),
            source,
        },
        by,
    }
}

fn frame(name: &str) -> (Input, Event<Dynamic>) {
    let data: Value = serde_json::from_str(include_str!("../../../protocol/suite.json")).unwrap();
    let Packet::Timed(i, e) = decode(&data["frames"][name], &mut Default::default()).unwrap()
    else {
        panic!()
    };
    (i, *e)
}

fn send(
    ep: &mut Endpoint<&mut Mock, (), Dynamic>,
    i: &Installation<Dynamic>,
    name: &str,
    at: u64,
) -> Check<Option<Write<Dynamic>>> {
    let (input, event) = frame(name);
    let source = if input.by == Role::Observer {
        Source::Measurement
    } else {
        Source::Local
    };
    ep.deliver(route(i, input.by, source), input.key, &event, || at)
}

#[test]
fn changes_rejected_at_the_first_boundary() {
    let mut sample = sample();
    let i = lock::preflight(&sample, &mut Default::default()).unwrap();
    assert_eq!(lock::hex(&i.release_id), sample["binding"]["release_id"]);
    sample["installed"]["skill"] = json!(lock::hex(&lock::hash(b"other")));
    assert_eq!(
        lock::preflight(&sample, &mut Default::default()),
        Err(Failure::ArtifactMismatch)
    );
    sample["binding"]["run"] = json!("another");
    assert_eq!(
        lock::preflight(&sample, &mut Default::default()),
        Err(Failure::WrongBinding)
    );
    sample["release"]["parent"] = json!(lock::hex(&i.release_id));
    assert_eq!(
        lock::preflight(&sample, &mut Default::default()),
        Err(Failure::WrongRelease)
    );
    sample["release"]["contract"]["tick_ns"] = json!("1");
    assert_eq!(
        lock::preflight(&sample, &mut Default::default()),
        Err(Failure::IncompatibleProfile)
    );
}

#[test]
fn foreign_routes_do_not_read_the_clock_or_consume_candidates() {
    let i = lock::preflight(&sample(), &mut Default::default()).unwrap();
    let mut device = Mock::default();
    {
        let mut ep = i.clone().open(&mut device).unwrap();
        for (at, name) in ["grant", "o1", "p1"].into_iter().enumerate() {
            send(&mut ep, &i, name, at as u64).unwrap();
        }
        let (input, event) = frame("c1");
        let valid = route(&i, input.by, Source::Local);
        let never = || panic!("wrong ingress reached device clock");
        let mut other = valid;
        other.binding_id[31] ^= 1;
        other.origin.world = World::Physical;
        assert_eq!(
            ep.deliver(other, input.key, &event, never),
            Err(Error::WrongBinding)
        );
        other.binding_id = i.binding_id;
        assert_eq!(
            ep.deliver(other, input.key, &event, never),
            Err(Error::WrongWorld)
        );
        other.origin.world = World::Simulation;
        other.origin.run = Id::new("other").unwrap();
        assert_eq!(
            ep.deliver(other, input.key, &event, never),
            Err(Error::WrongRun)
        );
        other.origin.run = i.scope.run();
        other.origin.source = Source::Replay;
        assert_eq!(
            ep.deliver(other, input.key, &event, never),
            Err(Error::WrongSource)
        );
        let w = send(&mut ep, &i, "c1", 4).unwrap().unwrap();
        assert_eq!((w.starts_ns, w.ends_ns), (4, 6));
        assert_eq!(send(&mut ep, &i, "c1", 6), Err(Error::NoCandidate));
    }
    assert_eq!(device.0.len(), 1);
}

#[test]
fn late_delivery_uses_execution_clock_and_silence_still_expires() {
    let i = lock::preflight(&sample(), &mut Default::default()).unwrap();
    let mut device = Mock::default();
    {
        let mut ep = i.clone().open(&mut device).unwrap();
        for (at, name) in ["grant", "o1", "p1"].into_iter().enumerate() {
            send(&mut ep, &i, name, at as u64).unwrap();
        }
        // The packet claims t=3. At actual delivery t=8 the tick ends exactly at expiry.
        assert_eq!(send(&mut ep, &i, "c1", 8), Err(Error::InvalidWindow));
        ep.tick(120).unwrap();
        assert_eq!(ep.resource().status().cause, Cause::Expired);
        assert_eq!(ep.resource().pending(), None);
    }
    assert!(device.0.is_empty());
}

#[test]
fn reconfiguration_can_drain_but_never_resurrect_a_binding() {
    for event in [Event::Reconnect(4), Event::Context(Id::new("M13").unwrap())] {
        let i = lock::preflight(&sample(), &mut Default::default()).unwrap();
        let mut device = Mock::default();
        let mut ep = i.clone().open(&mut device).unwrap();
        let platform = route(&i, Role::Platform, Source::Local);
        let key = Key::resource_only(i.profile.resource);
        ep.deliver(platform, key, &Event::Context(i.profile.context), || 0)
            .unwrap();
        assert_eq!(
            ep.deliver(platform, key, &Event::Reconnect(3), || 0),
            Err(Error::WrongEpoch)
        );
        assert!(!ep.draining());
        send(&mut ep, &i, "grant", 0).unwrap();
        ep.deliver(platform, key, &event, || 2).unwrap();
        assert!(ep.draining());
        assert_eq!(ep.resource().status().phase, Phase::Retiring);
        ep.deliver(platform, key, &Event::Context(i.profile.context), || 3)
            .unwrap();
        send(&mut ep, &i, "effect", 90).unwrap();
        send(&mut ep, &i, "exit", 91).unwrap();
        assert_eq!(ep.resource().status().phase, Phase::Closed);
        let (input, Event::Delegate(mut g)) = frame("grant") else {
            panic!()
        };
        g.epoch = ep.resource().profile().epoch;
        let next = Key {
            generation: 8,
            ..input.key
        };
        assert_eq!(
            ep.deliver(
                route(&i, input.by, Source::Local),
                next,
                &Event::Delegate(g),
                || 92
            ),
            Err(Error::RetiredBinding)
        );
    }
}
