//! One independent C3 writer per simulated motor. All wall time is outside
//! simulation time. The plant is an integer counter, with no device I/O.
use crate::{hash, text};
use serde_json::{Value, json};
use std::cell::RefCell;
use std::rc::Rc;
use weftlark::*;
use weftlark_wire::usage;

const STEP: u64 = 1_000_000;
const TTL: u64 = 20 * STEP;
const START: u64 = 5 * STEP;
const TARGET: i32 = 6;

fn id(s: &str) -> Id {
    Id::new(s).expect("the example uses short tokens")
}

#[derive(Default)]
struct Plant {
    mm: i32,
    writes: u32,
    last_end: u64,
    // An exact, single-use command prepared outside the callback.
    armed: Option<Write>,
}

struct Motor(Rc<RefCell<Plant>>);

impl Platform for Motor {
    fn try_write(&mut self, command: Write) -> bool {
        let mut plant = self.0.borrow_mut();
        if plant.armed.take() != Some(command) {
            return false;
        }
        plant.mm += command.values.as_slice()[0];
        plant.writes += 1;
        plant.last_end = command.ends_ns;
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        self.0.borrow_mut().armed = None;
    }
}

pub struct Axis {
    plant: Rc<RefCell<Plant>>,
    lane: Resource<Motor>,
    key: Key,
    pin: String,
    membership: String,
    plan: String,
    plan_until: u64,
    member: String,
    since: u64,
    deadline: u64,
    seq: u32,
    pending: Option<Value>,
}

impl Axis {
    pub fn new(
        member: &str,
        job: &str,
        generation: u32,
        candidate: &weftlark_wire::membership::Candidate,
        since: u64,
        mm: i32,
    ) -> Self {
        let selection = candidate.selection();
        let instance = &selection["members"][member];
        let resource = id(&format!("motor.{member}"));
        let key = Key {
            resource,
            task: id(job),
            generation,
        };
        let membership = hash(selection);
        let pin = hash(
            &json!({"membership":membership,"member":member,"generation":generation,
                               "plant":"discrete.1","initial_mm":mm,"goal_mm":TARGET}),
        );
        let skill = Skill {
            name: id("axis"),
            revision: id("1"),
            mode: id("suggest"),
            criterion: id("readback"),
        };
        let profile = Profile {
            resource,
            profile: id("axis.1"),
            clock: id("sim"),
            frame: id("rail"),
            context: id("cal.1"),
            epoch: instance["incarnation"].as_u64().unwrap() as u32,
            floor: generation - 1,
            tick_ns: STEP,
            ttl_ns: TTL,
            skill,
            axes: Axes::from_slice(&[weftlark::Axis {
                name: id("delta"),
                unit: id("mm"),
                min: -3,
                max: 3,
                max_step: 6,
                initial: 0,
            }])
            .unwrap(),
            inputs: Axes::from_slice(&[Signal {
                name: id("position"),
                unit: id("mm"),
            }])
            .unwrap(),
        };
        let deadline = text(selection, "until_ns").parse().unwrap();
        let grant = Grant {
            profile: profile.profile,
            epoch: profile.epoch,
            context: profile.context,
            skill,
            goal: id("target.6"),
            deadline_ns: deadline,
            lower: Values::from_slice(&[-3]).unwrap(),
            upper: Values::from_slice(&[3]).unwrap(),
        };
        let plant = Rc::new(RefCell::new(Plant {
            mm,
            ..Plant::default()
        }));
        let mut lane = Resource::bind(profile, Motor(plant.clone())).unwrap();
        lane.receive(since, Role::Issuer, key, &Event::Delegate(grant))
            .unwrap();
        Self {
            plant,
            lane,
            key,
            pin,
            membership,
            plan: text(selection, "plan").to_owned(),
            plan_until: candidate.plan_until_ns(),
            member: member.to_owned(),
            since,
            deadline,
            seq: 0,
            pending: None,
        }
    }

    fn send(&mut self, now: u64, event: Event) -> Check<Option<Write>> {
        self.lane.receive(now, event.role(), self.key, &event)
    }
    fn stamp(&self, at: u64) -> Stamp {
        Stamp {
            sampled_ns: at,
            error_ns: 0,
            clock: self.lane.profile().clock,
            context: self.lane.profile().context,
        }
    }

    pub fn sample(&mut self, now: u64) -> Value {
        let position = self.plant.borrow().mm;
        self.seq += 1;
        self.send(
            now,
            Event::Observe(Observe {
                sample: self.seq,
                stamp: self.stamp(now),
                clear: true,
                values: Values::from_slice(&[position]).unwrap(),
            }),
        )
        .unwrap();
        let q = json!({"job":self.key.task.as_str(),"membership":self.membership,"member":self.member,
            "incarnation":self.lane.profile().epoch,"generation":self.key.generation,"seq":self.seq,
            "sampled_ns":now.to_string(),"position_mm":position,"goal_mm":TARGET});
        self.pending = Some(q.clone());
        q
    }

    /// The instantaneous simulated step uses a zero delivery bound. The
    /// earlier policy call can take arbitrarily long on the simulation clock.
    fn history(&self, q: &Value, delta: i32, now: u64, until: u64) -> Value {
        let at: u64 = text(q, "sampled_ns").parse().unwrap();
        let mapping = hash(&json!(["encoder", "sim", 1]));
        let rule = |phase: &str| {
            json!({"phase":phase,"clock":"sim","epoch":1,"source":"encoder",
                                    "mapping":mapping,"ttl_ns":TTL.to_string()})
        };
        let intent = json!({"use":"1","pin":self.pin,"membership":self.membership,"plan":self.plan,
            "run":"cell","resource":self.key.resource.as_str(),"member":self.member,
            "task":self.key.task.as_str(),"generation":self.key.generation,"seq":self.seq,
            "clock":"sim","clock_epoch":1,"epoch":self.lane.profile().epoch,
            "action":hash(&json!([delta])),"accepted_ns":self.since.to_string(),
            "expires_ns":self.deadline.to_string(),"deadline_ns":self.deadline.to_string(),
            "plan_until_ns":self.plan_until.to_string(),"tick_ns":STEP.to_string(),"watch_ns":(2*STEP).to_string(),
            "requirements":{"entry":rule("entry"),"position":rule("continuous")}});
        let fact = |end: u64| {
            json!({"sample":self.seq,"evidence":hash(q),"mapping":mapping,
            "lower_ns":q["sampled_ns"],"upper_ns":q["sampled_ns"],"arrived_ns":q["sampled_ns"],
            "state":"pass","until_ns":end.to_string()})
        };
        json!({"first":{"current":hash(&intent),"at_ns":now.to_string(),"bound_ns":"0",
            "authority":"pass","facts":{"entry":fact(at+START),"position":fact(until)}},
            "intent":intent,"actual":null,"watch":[]})
    }

    pub fn apply(&mut self, now: u64, until: u64, response: &Value) -> Value {
        let Some(q) = self.pending.as_ref() else {
            return json!({"code":"no_request"});
        };
        if response["request"] != hash(q) || response.as_object().is_none_or(|o| o.len() != 2) {
            return json!({"code":"wrong_request"});
        }
        let Some(delta) = response["delta_mm"]
            .as_i64()
            .and_then(|v| i32::try_from(v).ok())
        else {
            return json!({"code":"invalid_delta"});
        };
        let q = self.pending.take().unwrap();
        let values = Values::from_slice(&[delta]).unwrap();
        let proposal = Proposal {
            seq: self.seq,
            sample: self.seq,
            expires_ns: self.deadline,
            values,
        };
        if let Err(e) = self.send(now, Event::Propose(proposal)) {
            return json!({"code":e.as_str(),"stop":true});
        }
        // In this synchronous bench the domain cannot advance or change
        // membership between the check and the single in-memory write.
        let mut history = self.history(&q, delta, now, until);
        let review = usage::review(&history).unwrap();
        let allowed = review["first"]["verdict"] == "pass";
        let expected = Write {
            key: self.key,
            seq: self.seq,
            starts_ns: now,
            ends_ns: now + STEP,
            values,
        };
        if allowed {
            self.plant.borrow_mut().armed = Some(expected);
        }
        let written = allowed && self.send(now, Event::Commit(self.seq)) == Ok(Some(expected));
        self.plant.borrow_mut().armed = None;
        let proof = hash(&json!([
            self.pin,
            self.seq,
            self.plant.borrow().mm,
            written
        ]));
        history["actual"] = json!({"intent":hash(&history["intent"]),"proof":proof,"written":written,
            "at_ns":now.to_string(),"intact":"pass"});
        let audit = usage::review(&history).unwrap();
        let code = if !allowed {
            text(&audit["first"], "reason")
        } else if written {
            "ok"
        } else {
            "not_written"
        };
        json!({"code":code,"stop":!written,"history":history,"audit":audit,"state":self.state()})
    }

    pub fn position(&self) -> i32 {
        self.plant.borrow().mm
    }

    pub fn state(&self) -> Value {
        let plant = self.plant.borrow();
        json!({"member":self.member,"position_mm":plant.mm,"writes":plant.writes,
            "phase":self.lane.status().phase.as_str(),"last_end_ns":plant.last_end.to_string()})
    }

    pub fn stop(&mut self, now: u64) {
        self.pending = None;
        self.send(now, Event::Veto(true)).unwrap();
    }

    /// Only the simulated independent survey may call this after retirement.
    pub fn exit(&mut self, now: u64) -> bool {
        if self.lane.status().phase == Phase::Closed {
            return true;
        }
        if self.lane.status().phase != Phase::Retiring || now < self.plant.borrow().last_end {
            return false;
        }
        let proof = Effect {
            proof: 1,
            stamp: self.stamp(now),
            exited: true,
        };
        self.send(now, Event::Effect(proof)).is_ok() && self.send(now, Event::Exit(1)).is_ok()
    }
}
