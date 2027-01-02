//! Bounded native capture and offline JSON Lines export for one base resource.
//! Freeze the symbol table before binding. Capture the actual initial profile.
//! A replay compares decisions, it cannot reproduce hardware or external gates.
use crate::Names;
use serde_json::{Value, json};
use weftlark::*;

struct Entry<S: Storage> {
    input: Input,
    event: Event<S>,
    status: Status,
    result: Check<Option<Write<S>>>,
}

/// Fixed record budget selected before binding. The callback only copies
/// inline values. No file operations or growth occur in the control loop.
pub struct Journal<'a, const N: usize = 32, const M: usize = N> {
    names: &'a Names,
    initial: Option<Profile<Inline<N, M>>>,
    reused: bool,
    entries: Vec<Entry<Inline<N, M>>>,
    limit: usize,
    dropped: usize,
}

#[derive(Debug, PartialEq, Eq)]
pub enum ExportError {
    Incomplete { dropped: usize },
    Unresolved(Id),
    Unbound,
    Reused,
}

/// Parallel input and recorded reply values, including initial configuration.
/// Serialize each pair in order, one JSON object per line in each file.
pub type Trace = Vec<(Value, Value)>;
type Export<T> = Result<T, ExportError>;

impl<'a, const N: usize, const M: usize> Journal<'a, N, M> {
    /// The limit excludes the successful initial configuration. Use one
    /// journal per resource and the issuing table for all long tokens.
    pub fn new(names: &'a Names, limit: usize) -> Self {
        Self {
            names,
            initial: None,
            reused: false,
            entries: Vec::with_capacity(limit),
            limit,
            dropped: 0,
        }
    }

    pub fn dropped(&self) -> usize {
        self.dropped
    }

    /// Allocate and resolve names after leaving the control loop. Fail the
    /// whole export on a gap so a truncated prefix cannot masquerade as a run.
    pub fn export(&self) -> Export<Trace> {
        let initial = self.initial.as_ref().ok_or(ExportError::Unbound)?;
        if self.reused {
            return Err(ExportError::Reused);
        }
        if self.dropped > 0 {
            return Err(ExportError::Incomplete {
                dropped: self.dropped,
            });
        }
        let mut trace = Vec::with_capacity(self.entries.len() + 1);
        trace.push((
            configure(self.names, initial)?,
            reply::<Inline<N, M>>(Status::default(), &Ok(None)),
        ));
        for entry in &self.entries {
            trace.push((
                event(self.names, entry.input, &entry.event)?,
                reply(entry.status, &entry.result),
            ));
        }
        Ok(trace)
    }
}

impl<const N: usize, const M: usize> Audit<Inline<N, M>> for Journal<'_, N, M> {
    fn configured(&mut self, profile: &Profile<Inline<N, M>>) {
        self.reused |= self.initial.is_some() || !self.entries.is_empty();
        self.initial = Some(*profile);
    }

    fn record(
        &mut self,
        input: Input,
        event: &Event<Inline<N, M>>,
        status: Status,
        result: &Check<Option<Write<Inline<N, M>>>>,
    ) {
        if self.entries.len() == self.limit {
            self.dropped = self.dropped.saturating_add(1);
        } else {
            self.entries.push(Entry {
                input,
                event: *event,
                status,
                result: *result,
            });
        }
    }
}

fn reply<S: Storage>(s: Status, result: &Check<Option<Write<S>>>) -> Value {
    let write = result.as_ref().ok().and_then(Option::as_ref).map(
        |w| json!({"seq":w.seq, "ends_ns":w.ends_ns.to_string(), "values":w.values.as_slice()}),
    );
    json!({
        "ok":result.is_ok(), "code":result.as_ref().err().map_or("ok", |e| e.as_str()),
        "generation":s.generation, "phase":s.phase.as_str(), "cause":s.cause.as_str(),
        "outcome":s.outcome.as_str(), "write":write,
    })
}

fn name(names: &Names, id: &Id) -> Export<String> {
    names
        .resolve(id)
        .map(str::to_owned)
        .ok_or(ExportError::Unresolved(*id))
}

fn skill(names: &Names, s: Skill, v: &mut Value) -> Export<()> {
    v["skill"] = name(names, &s.name)?.into();
    v["revision"] = name(names, &s.revision)?.into();
    v["mode"] = name(names, &s.mode)?.into();
    v["criterion"] = name(names, &s.criterion)?.into();
    Ok(())
}

fn configure<S: Storage>(names: &Names, p: &Profile<S>) -> Export<Value> {
    let id = |i| name(names, &i);
    let mut axes = Vec::new();
    for a in p.axes.as_slice() {
        axes.push(json!({"name":id(a.name)?, "unit":id(a.unit)?, "min":a.min,
                         "max":a.max, "max_step":a.max_step, "initial":a.initial}));
    }
    let mut inputs = Vec::new();
    for s in p.inputs.as_slice() {
        inputs.push(json!({"name":id(s.name)?, "unit":id(s.unit)?}));
    }
    let mut v = json!({
        "v":PROTOCOL_VERSION, "op":"configure", "resource":id(p.resource)?,
        "profile":id(p.profile)?, "clock":id(p.clock)?, "frame":id(p.frame)?,
        "context":id(p.context)?, "epoch":p.epoch, "floor":p.floor,
        "tick_ns":p.tick_ns.to_string(), "ttl_ns":p.ttl_ns.to_string(),
        "axes":axes, "inputs":inputs,
    });
    skill(names, p.skill, &mut v)?;
    Ok(v)
}

fn role(r: Role) -> &'static str {
    match r {
        Role::Issuer => "issuer",
        Role::Provider => "provider",
        Role::Advisor => "advisor",
        Role::Observer => "observer",
        Role::Writer => "writer",
        Role::Device => "device",
        Role::Verifier => "verifier",
        Role::Platform => "platform",
    }
}
fn grade(g: Grade) -> &'static str {
    match g {
        Grade::Pass => "pass",
        Grade::Fail => "fail",
        Grade::Unknown => "unknown",
    }
}

fn event<S: Storage>(names: &Names, i: Input, e: &Event<S>) -> Export<Value> {
    let id = |i| name(names, &i);
    let mut v = match e {
        Event::Tick => json!({"op":"tick"}),
        Event::Veto(a) => json!({"op":"veto","active":a}),
        Event::Reconnect(epoch) => json!({"op":"reconnect","epoch":epoch}),
        Event::Context(c) => json!({"op":"context","context":id(*c)?}),
        Event::Delegate(g) => {
            let mut d = json!({"op":"delegate","profile":id(g.profile)?,"epoch":g.epoch,
                "context":id(g.context)?,"goal":id(g.goal)?,"deadline_ns":g.deadline_ns.to_string(),
                "lower":g.lower.as_slice(),"upper":g.upper.as_slice()});
            skill(names, g.skill, &mut d)?;
            d
        }
        Event::Observe(o) => {
            json!({"op":"observe","sample":o.sample,"clear":o.clear,"values":o.values.as_slice()})
        }
        Event::Ask(a) => {
            json!({"op":"ask","request":a.request,"reason":id(a.reason)?,"until_ns":a.until_ns.to_string()})
        }
        Event::Advise(a) => {
            json!({"op":"advise","request":a.request,"context":id(a.context)?,"goal":id(a.goal)?,"hint":id(a.hint)?})
        }
        Event::Resume(r) => json!({"op":"resume","request":r.request,"sample":r.sample}),
        Event::Propose(p) => {
            json!({"op":"propose","seq":p.seq,"sample":p.sample,"expires_ns":p.expires_ns.to_string(),"values":p.values.as_slice()})
        }
        Event::Commit(seq) => json!({"op":"commit","seq":seq}),
        Event::Ack(seq) => json!({"op":"ack","seq":seq}),
        Event::Finish => json!({"op":"finish"}),
        Event::Revoke => json!({"op":"revoke"}),
        Event::Effect(o) => json!({"op":"effect","proof":o.proof,"exited":o.exited}),
        Event::Violation(proof) => json!({"op":"violation","proof":proof}),
        Event::Verify(a) => json!({"op":"verify","proof":a.proof,"criterion":id(a.criterion)?,
            "goal":id(a.goal)?,"target":grade(a.target),"constraints":grade(a.constraints),
            "history":grade(a.history)}),
        Event::Exit(proof) => json!({"op":"exit","proof":proof}),
    };
    let stamp = match e {
        Event::Observe(o) => Some(o.stamp),
        Event::Effect(o) => Some(o.stamp),
        _ => None,
    };
    if let Some(s) = stamp {
        v["clock"] = id(s.clock)?.into();
        v["context"] = id(s.context)?.into();
        v["sampled_ns"] = s.sampled_ns.to_string().into();
        v["error_ns"] = s.error_ns.to_string().into();
    }
    v["v"] = PROTOCOL_VERSION.into();
    v["resource"] = id(i.key.resource)?.into();
    v["by"] = role(i.by).into();
    v["at_ns"] = i.at_ns.to_string().into();
    if !e.resource_only() {
        v["task"] = id(i.key.task)?.into();
        v["generation"] = i.key.generation.into();
    }
    Ok(v)
}
