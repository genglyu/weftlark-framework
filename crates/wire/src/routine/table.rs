//! Cold path for a portable, data-only action library and rule table.
use super::{count, integer, name, vector};
use crate::Names;
use crate::lock::{fields, manifest_id};
use crate::parse::{parse, time};
use serde_json::Value;
use std::collections::BTreeMap;
use weftlark::routine::{Action, Approach, Machine, Node, Program, Run, Test};
use weftlark::{Buffer, Check, Digest, Dynamic, Error, Id, Profile, Signal};

type Index<'a> = BTreeMap<&'a str, usize>;

fn index(items: &[Value]) -> Option<Index<'_>> {
    let mut result = Index::new();
    for (i, item) in items.iter().enumerate() {
        let label = item["name"].as_str()?;
        if !Id::is_token(label) || result.insert(label, i).is_some() {
            return None;
        }
    }
    Some(result)
}

fn channels(items: &[Value], names: &mut Names) -> Option<Vec<Signal>> {
    items
        .iter()
        .map(|v| {
            fields(v, &["name", "unit"]).then_some(())?;
            Some(Signal {
                name: name(names, v, "name")?,
                unit: name(names, v, "unit")?,
            })
        })
        .collect()
}

fn tests(v: &Value, names: &mut Names) -> Option<Vec<Test>> {
    v.as_array()?
        .iter()
        .map(|item| {
            fields(item, &["source", "unit", "min", "max"]).then_some(())?;
            Some(Test {
                source: name(names, item, "source")?,
                unit: name(names, item, "unit")?,
                min: integer(&item["min"])?,
                max: integer(&item["max"])?,
            })
        })
        .collect()
}

struct Entry {
    primitive: Approach<Dynamic>,
    criterion: Id,
    execution: Vec<Test>,
    outcome: Vec<Test>,
}

fn entry(v: &Value, names: &mut Names, axes: usize) -> Option<Entry> {
    fields(
        v,
        &[
            "name",
            "criterion",
            "target",
            "step",
            "execution",
            "outcome",
        ],
    )
    .then_some(())?;
    Some(Entry {
        primitive: Approach {
            target: vector(&v["target"], axes)?,
            step: vector(&v["step"], axes)?,
        },
        criterion: name(names, v, "criterion")?,
        execution: tests(&v["execution"], names)?,
        outcome: tests(&v["outcome"], names)?,
    })
}

fn rule(v: &Value, inputs: &Index<'_>, actions: &Index<'_>, nodes: &Index<'_>) -> Option<Node> {
    let edge = |key: &str| nodes.get(v[key].as_str()?).copied();
    match v["op"].as_str()? {
        "if" if fields(v, &["name", "op", "input", "at_least", "yes", "no"]) => Some(Node::If {
            input: *inputs.get(v["input"].as_str()?)?,
            at_least: integer(&v["at_least"])?,
            yes: edge("yes")?,
            no: edge("no")?,
        }),
        "call" if fields(v, &["name", "op", "action", "pass", "fail"]) => Some(Node::Call {
            action: *actions.get(v["action"].as_str()?)?,
            pass: edge("pass")?,
            fail: edge("fail")?,
        }),
        "ask" if fields(v, &["name", "op"]) => Some(Node::Ask),
        "finish" if fields(v, &["name", "op"]) => Some(Node::Finish),
        _ => None,
    }
}

/// Owned tables decoded once, outside the control loop. The checks involving
/// the installed profile, writer and control graph run at [`Table::start`].
pub struct Library {
    inputs: Vec<Signal>,
    axes: Vec<Signal>,
    actions: Vec<Entry>,
    nodes: Vec<Node>,
    limit: u32,
    tick_ns: u64,
    ttl_ns: u64,
    wait_ns: u64,
}

impl Library {
    /// Read a standalone program with an independently pinned canonical digest.
    /// Use the same symbol table for the profile, run and sensor adapters.
    pub fn load(source: &mut [u8], pin: &Digest, names: &mut Names) -> Option<Self> {
        let v = parse(source)?;
        (manifest_id(&v) == *pin).then_some(())?;
        Self::decode(&v, names)
    }

    pub(super) fn decode(v: &Value, names: &mut Names) -> Option<Self> {
        fields(
            v,
            &[
                "v", "inputs", "axes", "actions", "nodes", "limit", "tick_ns", "ttl_ns", "wait_ns",
            ],
        )
        .then_some(())?;
        (v["v"] == "routine.1").then_some(())?;
        let inputs = v["inputs"].as_array()?;
        let axes = v["axes"].as_array()?;
        let actions = v["actions"].as_array()?;
        let nodes = v["nodes"].as_array()?;
        let (signals, calls, labels) = (index(inputs)?, index(actions)?, index(nodes)?);
        index(axes)?;
        Some(Self {
            inputs: channels(inputs, names)?,
            axes: channels(axes, names)?,
            actions: actions
                .iter()
                .map(|a| entry(a, names, axes.len()))
                .collect::<Option<_>>()?,
            nodes: nodes
                .iter()
                .map(|n| rule(n, &signals, &calls, &labels))
                .collect::<Option<_>>()?,
            limit: count(&v["limit"])?,
            tick_ns: time(&v["tick_ns"])?,
            ttl_ns: time(&v["ttl_ns"])?,
            wait_ns: time(&v["wait_ns"])?,
        })
    }

    /// Resolve action and measurement slices. Reuse this view for new runs.
    pub fn table(&self) -> Table<'_> {
        Table {
            library: self,
            actions: self
                .actions
                .iter()
                .map(|entry| Action {
                    primitive: entry.primitive.clone(),
                    criterion: entry.criterion,
                    execution: &entry.execution,
                    outcome: &entry.outcome,
                })
                .collect(),
        }
    }
}

/// Borrows an immutable program. No JSON or name lookup happens in a step.
pub struct Table<'a> {
    library: &'a Library,
    actions: Vec<Action<'a, Approach<Dynamic>>>,
}

impl Table<'_> {
    /// Check the ordered port, units, clock and timing against a bound resource.
    /// The host supplies the actual last command, correct skill and fresh grant.
    /// Authority, axis limits and revocation still belong to the final writer.
    pub fn start<'a>(
        &'a self,
        profile: &Profile<Dynamic>,
        run: Run<Dynamic>,
        originals: &'a mut [Digest],
    ) -> Check<Machine<'a, Dynamic>> {
        let l = self.library;
        if !profile.valid()
            || profile.resource != run.key.resource
            || run.key.generation <= profile.floor
            || profile
                .axes
                .as_slice()
                .iter()
                .zip(run.initial.as_slice())
                .any(|(a, value)| !(a.min..=a.max).contains(value))
            || profile.context != run.context
            || profile.clock != run.clock
            || profile.tick_ns != l.tick_ns
            || profile.ttl_ns != l.ttl_ns
            || profile.inputs.as_slice() != l.inputs
            || !profile
                .axes
                .as_slice()
                .iter()
                .map(|a| Signal {
                    name: a.name,
                    unit: a.unit,
                })
                .eq(l.axes.iter().copied())
        {
            return Err(Error::WrongBinding);
        }
        self.open(run, originals)
    }

    pub(super) fn open<'a>(
        &'a self,
        run: Run<Dynamic>,
        originals: &'a mut [Digest],
    ) -> Check<Machine<'a, Dynamic>> {
        let l = self.library;
        if run.initial.len() != l.axes.len() {
            return Err(Error::AxisCount);
        }
        Machine::start(
            Program {
                inputs: l.inputs.len(),
                actions: &self.actions,
                nodes: &l.nodes,
                limit: l.limit,
                tick_ns: l.tick_ns,
                ttl_ns: l.ttl_ns,
                wait_ns: l.wait_ns,
            },
            run,
            originals,
        )
    }
}
