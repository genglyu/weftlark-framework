use serde_json::{Map, Value};
use weftlark::*;
const INVALID: Error = Error::InvalidEvent;

struct Fields<'a> {
    m: &'a Map<String, Value>,
    n: usize,
}
fn number(v: &Value) -> Check<i32> {
    v.as_i64().and_then(|i| i.try_into().ok()).ok_or(INVALID)
}
impl<'a> Fields<'a> {
    fn new(v: &'a Value) -> Check<Self> {
        Ok(Self {
            m: v.as_object().ok_or(INVALID)?,
            n: 0,
        })
    }
    fn get(&mut self, k: &str) -> Check<&'a Value> {
        self.n += 1;
        self.m.get(k).ok_or(INVALID)
    }
    fn done(&self) -> Check {
        if self.m.len() != self.n {
            Err(INVALID)
        } else {
            Ok(())
        }
    }
    fn text(&mut self, k: &str) -> Check<&'a str> {
        self.get(k)?.as_str().ok_or(INVALID)
    }
    fn id(&mut self, k: &str) -> Check<Id> {
        Id::new(self.text(k)?)
    }
    fn time(&mut self, k: &str) -> Check<u64> {
        let s = self.text(k)?;
        if (s.len() > 1 && s.starts_with('0')) || !s.bytes().all(|b| b.is_ascii_digit()) {
            return Err(INVALID);
        }
        s.parse::<u64>()
            .ok()
            .filter(|t| *t <= MAX_TIME)
            .ok_or(INVALID)
    }
    fn bool(&mut self, k: &str) -> Check<bool> {
        self.get(k)?.as_bool().ok_or(INVALID)
    }
    fn integer(&mut self, k: &str) -> Check<i32> {
        number(self.get(k)?)
    }
    fn count(&mut self, k: &str) -> Check<u32> {
        self.get(k)?
            .as_u64()
            .and_then(|i| i.try_into().ok())
            .ok_or(INVALID)
    }
    fn positive(&mut self, k: &str) -> Check<u32> {
        let n = self.count(k)?;
        if n == 0 { Err(INVALID) } else { Ok(n) }
    }
    fn vector(&mut self, k: &str) -> Check<Values> {
        let a = self
            .get(k)?
            .as_array()
            .filter(|a| (1..=MAX_AXES).contains(&a.len()))
            .ok_or(INVALID)?;
        let mut data = [0; MAX_AXES];
        for (i, v) in a.iter().enumerate() {
            data[i] = number(v)?
        }
        Values::from_slice(&data[..a.len()])
    }
    fn skill(&mut self) -> Check<Skill> {
        Ok(Skill {
            name: self.id("skill")?,
            revision: self.id("revision")?,
            mode: self.id("mode")?,
            criterion: self.id("criterion")?,
        })
    }
    fn profile(&mut self, resource: Id) -> Check<Profile> {
        let list = self
            .get("axes")?
            .as_array()
            .filter(|a| (1..=MAX_AXES).contains(&a.len()))
            .ok_or(INVALID)?;
        let mut axes = [Axis::default(); MAX_AXES];
        for (i, v) in list.iter().enumerate() {
            let mut f = Fields::new(v)?;
            axes[i] = Axis {
                name: f.id("name")?,
                unit: f.id("unit")?,
                min: f.integer("min")?,
                max: f.integer("max")?,
                max_step: f.integer("max_step")?,
                initial: f.integer("initial")?,
            };
            if axes[i].max_step <= 0 {
                return Err(INVALID);
            }
            f.done()?;
        }
        Ok(Profile {
            resource,
            axes: Axes::from_slice(&axes[..list.len()])?,
            profile: self.id("profile")?,
            clock: self.id("clock")?,
            frame: self.id("frame")?,
            context: self.id("context")?,
            epoch: self.positive("epoch")?,
            floor: self.count("floor")?,
            skill: self.skill()?,
            tick_ns: self.time("tick_ns")?,
            ttl_ns: self.time("ttl_ns")?,
        })
    }
    fn stamp(&mut self) -> Check<Stamp> {
        Ok(Stamp {
            clock: self.id("clock")?,
            context: self.id("context")?,
            sampled_ns: self.time("sampled_ns")?,
            error_ns: self.time("error_ns")?,
        })
    }
    fn role(&mut self) -> Check<Role> {
        use Role::*;
        Ok(match self.text("by")? {
            "issuer" => Issuer,
            "provider" => Provider,
            "advisor" => Advisor,
            "observer" => Observer,
            "writer" => Writer,
            "device" => Device,
            "verifier" => Verifier,
            "platform" => Platform,
            _ => return Err(INVALID),
        })
    }
    fn grade(&mut self, k: &str) -> Check<Grade> {
        Ok(match self.text(k)? {
            "pass" => Grade::Pass,
            "fail" => Grade::Fail,
            "unknown" => Grade::Unknown,
            _ => return Err(INVALID),
        })
    }
    fn op(&mut self, op: &str) -> Check<Event> {
        Ok(match op {
            "tick" => Event::Tick,
            "veto" => Event::Veto(self.bool("active")?),
            "reconnect" => Event::Reconnect(self.positive("epoch")?),
            "context" => Event::Context(self.id("context")?),
            "delegate" => Event::Delegate(Grant {
                profile: self.id("profile")?,
                context: self.id("context")?,
                epoch: self.positive("epoch")?,
                skill: self.skill()?,
                goal: self.id("goal")?,
                deadline_ns: self.time("deadline_ns")?,
                lower: self.vector("lower")?,
                upper: self.vector("upper")?,
            }),
            "observe" => Event::Observe(Observe {
                stamp: self.stamp()?,
                sample: self.positive("sample")?,
                clear: self.bool("clear")?,
                values: self.vector("values")?,
            }),
            "ask" => Event::Ask(Ask {
                request: self.positive("request")?,
                reason: self.id("reason")?,
                until_ns: self.time("until_ns")?,
            }),
            "advise" => Event::Advise(Advice {
                request: self.positive("request")?,
                context: self.id("context")?,
                goal: self.id("goal")?,
                hint: self.id("hint")?,
            }),
            "resume" => Event::Resume(Resume {
                request: self.positive("request")?,
                sample: self.positive("sample")?,
            }),
            "propose" => Event::Propose(Proposal {
                seq: self.positive("seq")?,
                sample: self.positive("sample")?,
                expires_ns: self.time("expires_ns")?,
                values: self.vector("values")?,
            }),
            "commit" => Event::Commit(self.positive("seq")?),
            "ack" => Event::Ack(self.count("seq")?),
            "finish" => Event::Finish,
            "revoke" => Event::Revoke,
            "effect" => Event::Effect(Effect {
                stamp: self.stamp()?,
                proof: self.positive("proof")?,
                exited: self.bool("exited")?,
            }),
            "violation" => Event::Violation(self.positive("proof")?),
            "verify" => Event::Verify(Assessment {
                proof: self.positive("proof")?,
                criterion: self.id("criterion")?,
                goal: self.id("goal")?,
                target: self.grade("target")?,
                constraints: self.grade("constraints")?,
                history: self.grade("history")?,
            }),
            "exit" => Event::Exit(self.positive("proof")?),
            _ => return Err(INVALID),
        })
    }
}
pub enum Packet {
    Configure(Box<Profile>),
    Timed(Input, Box<Event>),
}
pub fn decode(v: &Value) -> Check<Packet> {
    let mut f = Fields::new(v)?;
    if f.text("v")? != PROTOCOL_VERSION {
        return Err(Error::UnsupportedVersion);
    }
    let resource = f.id("resource")?;
    let op = f.text("op")?;
    let input = if op == "configure" {
        Packet::Configure(Box::new(f.profile(resource)?))
    } else {
        let event = f.op(op)?;
        let mut key = Key {
            resource,
            generation: 0,
            task: Id::default(),
        };
        if !event.resource_only() {
            key.task = f.id("task")?;
            key.generation = f.positive("generation")?;
        }
        Packet::Timed(
            Input {
                at_ns: f.time("at_ns")?,
                by: f.role()?,
                key,
            },
            Box::new(event),
        )
    };
    f.done()?;
    Ok(input)
}

pub fn envelope(v: &Value, scope: Scope) -> Check<(&Value, Origin)> {
    let err = Error::InvalidScope;
    let m = v.as_object().filter(|o| o.len() == 5).ok_or(err)?;
    let token = |k: &str| -> Check<Id> {
        Id::new(m.get(k).and_then(Value::as_str).ok_or(err)?).map_err(|_| err)
    };
    let world = token("world")?;
    let run = token("run")?;
    let source = token("source")?;
    let event = m.get("event").filter(|e| e.is_object()).ok_or(err)?;
    if m.get("scope").and_then(Value::as_str).ok_or(err)? != SCOPE_VERSION {
        return Err(Error::UnsupportedScope);
    }
    let world = match world.as_str() {
        "simulation" => World::Simulation,
        "physical" => World::Physical,
        _ => return Err(err),
    };
    let source = match source.as_str() {
        "local" => Source::Local,
        "measurement" => Source::Measurement,
        "receipt" => Source::Receipt,
        "forecast" => Source::Forecast,
        "assessment" => Source::Assessment,
        "truth" => Source::Truth,
        "replay" => Source::Replay,
        _ => return Err(err),
    };
    let origin = Origin { world, run, source };
    scope.validate(origin)?;
    Ok((event, origin))
}
