use crate::Names;
use serde_json::{Map, Value};
use weftlark::*;
const INVALID: Error = Error::InvalidEvent;

struct Fields<'a, 't> {
    names: &'t mut Names,
    m: &'a Map<String, Value>,
    n: usize,
}
fn number(v: &Value) -> Check<i32> {
    v.as_i64().and_then(|i| i.try_into().ok()).ok_or(INVALID)
}
impl<'a, 't> Fields<'a, 't> {
    fn new(v: &'a Value, names: &'t mut Names) -> Check<Self> {
        Ok(Self {
            names,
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
        let text = self.text(k)?;
        self.names.intern(text)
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
    fn vector(&mut self, k: &str, empty: bool) -> Check<Shared<i32>> {
        let list = self
            .get(k)?
            .as_array()
            .filter(|a| empty || !a.is_empty())
            .ok_or(INVALID)?;
        let values = list.iter().map(number).collect::<Check<Vec<_>>>()?;
        Ok(values.into())
    }
    fn skill(&mut self) -> Check<Skill> {
        Ok(Skill {
            name: self.id("skill")?,
            revision: self.id("revision")?,
            mode: self.id("mode")?,
            criterion: self.id("criterion")?,
        })
    }
    fn profile(&mut self, resource: Id) -> Check<Profile<Dynamic>> {
        let list = self
            .get("axes")?
            .as_array()
            .filter(|a| !a.is_empty())
            .ok_or(INVALID)?;
        let mut axes = Vec::with_capacity(list.len());
        for v in list {
            let mut f = Fields::new(v, self.names)?;
            let axis = Axis {
                name: f.id("name")?,
                unit: f.id("unit")?,
                min: f.integer("min")?,
                max: f.integer("max")?,
                max_step: f.integer("max_step")?,
                initial: f.integer("initial")?,
            };
            if axis.max_step <= 0 {
                return Err(INVALID);
            }
            f.done()?;
            axes.push(axis);
        }
        let list = self.get("inputs")?.as_array().ok_or(INVALID)?;
        let mut inputs = Vec::with_capacity(list.len());
        for v in list {
            let mut f = Fields::new(v, self.names)?;
            inputs.push(Signal {
                name: f.id("name")?,
                unit: f.id("unit")?,
            });
            f.done()?;
        }
        Ok(Profile {
            resource,
            axes: axes.into(),
            inputs: inputs.into(),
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
    fn op(&mut self, op: &str) -> Check<Event<Dynamic>> {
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
                lower: self.vector("lower", false)?,
                upper: self.vector("upper", false)?,
            }),
            "observe" => Event::Observe(Observe {
                stamp: self.stamp()?,
                sample: self.positive("sample")?,
                clear: self.bool("clear")?,
                values: self.vector("values", true)?,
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
                values: self.vector("values", false)?,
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
    Configure(Box<Profile<Dynamic>>),
    Timed(Input, Box<Event<Dynamic>>),
}
pub fn decode(v: &Value, names: &mut Names) -> Check<Packet> {
    let mut f = Fields::new(v, names)?;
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

pub fn envelope<'a>(v: &'a Value, scope: Scope, names: &mut Names) -> Check<(&'a Value, Origin)> {
    let err = Error::InvalidScope;
    let m = v.as_object().filter(|o| o.len() == 5).ok_or(err)?;
    let token = |k: &str| -> Check<&str> {
        m.get(k)
            .and_then(Value::as_str)
            .filter(|s| Id::is_token(s))
            .ok_or(err)
    };
    let world = token("world")?;
    let run = names.intern(token("run")?)?;
    let source = token("source")?;
    let event = m.get("event").filter(|e| e.is_object()).ok_or(err)?;
    if m.get("scope").and_then(Value::as_str).ok_or(err)? != SCOPE_VERSION {
        return Err(Error::UnsupportedScope);
    }
    let world = match world {
        "simulation" => World::Simulation,
        "physical" => World::Physical,
        _ => return Err(err),
    };
    let source = match source {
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
