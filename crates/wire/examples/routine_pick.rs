//! Eight synthetic replays. Commands go to memory. Observations and final
//! inspections are fixed independently, never inferred from the commands.
#![forbid(unsafe_code)]
use serde_json::json;
use weftlark::routine::{Decision, Event as Local, Evidence, Reading, Run};
use weftlark::*;
use weftlark_wire::{
    Names,
    lock::manifest_id,
    routine::{Library, Table},
};

const MS: u64 = 1_000_000;
const PIN: &str = "11388e0f74fef882d14b8c9243f0e757b61a8016b0e941aa3ee429c91dbb1b7a";

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}
fn stamp(t: u64) -> Stamp {
    Stamp {
        clock: id("sim"),
        context: id("bench"),
        sampled_ns: t,
        error_ns: 0,
    }
}

struct Memory;
impl Platform<Dynamic> for Memory {
    fn try_write(&mut self, _: Write<Dynamic>) -> bool {
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

fn profile() -> Profile<Dynamic> {
    let axis = |name: &str, unit: &str, max, max_step| Axis {
        name: id(name),
        unit: id(unit),
        min: 0,
        max,
        max_step,
        initial: 0,
    };
    Profile {
        resource: id("hand"),
        profile: id("fixture"),
        clock: id("sim"),
        frame: id("palm"),
        context: id("bench"),
        epoch: 1,
        floor: 0,
        tick_ns: MS,
        ttl_ns: 5 * MS,
        skill: Skill {
            name: id("pick"),
            revision: id("gap.1"),
            mode: id("position"),
            criterion: id("named_part_at_13ms"),
        },
        axes: vec![axis("close", "mrad", 40, 10), axis("height", "mm", 25, 25)].into(),
        inputs: vec![
            ("present", "bool"),
            ("force", "mN"),
            ("aligned", "bool"),
            ("gap_um", "um"),
        ]
        .into_iter()
        .map(|(name, unit)| Signal {
            name: id(name),
            unit: id(unit),
        })
        .collect::<Vec<_>>()
        .into(),
    }
}

struct Case {
    name: &'static str,
    // Last local inspection at 11 ms. Lift encoder, load cell and object camera.
    lift: [Option<i32>; 3],
    // Independent station at 13 ms. Identity and current height, if available.
    station: Option<(&'static str, i32)>,
}

fn replay(table: &Table<'_>, case: Case) -> Check {
    let p = profile();
    let key = Key {
        resource: p.resource,
        task: id("part42"),
        generation: 1,
    };
    let run = id(case.name);
    let grant = Grant {
        profile: p.profile,
        epoch: p.epoch,
        context: p.context,
        skill: p.skill,
        goal: key.task,
        deadline_ns: 50 * MS,
        lower: vec![0, 0].into(),
        upper: vec![40, 25].into(),
    };
    let mut originals = [[0; 32]; 15];
    let mut machine = table.start(
        &p,
        Run {
            id: run,
            key,
            writer: id("drive"),
            clock: p.clock,
            context: p.context,
            starts_ns: 0,
            deadline_ns: grant.deadline_ns,
            initial: vec![0, 0].into(),
        },
        &mut originals,
    )?;
    let mut resource = Resource::bind(p, Memory)?;
    resource.receive(0, Role::Issuer, key, &Event::Delegate(grant))?;
    let mut writes = Vec::new();
    let mut local = Vec::new();

    // The second observation contains a force pulse while the gap is still wide.
    for (seq, force, gap) in [(1, 0, 0), (2, 45, 100), (3, 52, 200)] {
        let t = (4 * u64::from(seq) - 3) * MS;
        let frame = Observe {
            stamp: stamp(t),
            sample: seq,
            clear: true,
            values: vec![1, force, 1, gap].into(),
        };
        resource.receive(t, Role::Observer, key, &Event::Observe(frame.clone()))?;
        let Decision::Call { proposal, .. } = machine.advance(t, Local::Sense(&frame)).decision
        else {
            return Err(Error::WrongPhase);
        };
        resource.receive(t, Role::Provider, key, &Event::Propose(proposal))?;
        let w = resource
            .receive(t + MS, Role::Writer, key, &Event::Commit(seq))?
            .ok_or(Error::NoDispatch)?;
        writes.push(w.values.as_slice().to_vec());
        let receipt = machine.advance(t + MS, Local::Written(Some((run, &w))));
        if receipt.decision != Decision::Wait {
            return Err(Error::WrongBinding);
        }
        resource.receive(t + MS, Role::Device, key, &Event::Ack(seq))?;

        let at = t + 2 * MS;
        let read = |source: &str, unit: &str, value: Option<i32>| {
            value.map(|value| Reading {
                source: id(source),
                unit: id(unit),
                value,
                stamp: stamp(at),
                proof: manifest_id(&json!([case.name, source, unit, at, value])),
            })
        };
        let (criterion, readings) = if seq < 3 {
            (
                "advanced",
                vec![
                    read("finger.encoder", "mrad", Some(10)),
                    read("gap.camera", "um", Some(100)),
                ],
            )
        } else {
            let [encoder, pad, camera] = case.lift;
            (
                "held_25mm",
                vec![
                    read("lift.encoder", "mm", encoder),
                    read("pad.force", "mN", pad),
                    read("object.camera", "mm", camera),
                ],
            )
        };
        let report = Evidence {
            run,
            key,
            seq,
            criterion: id(criterion),
            readings: &readings,
        };
        let step = machine.advance(at, Local::Effect(Some(report)));
        if let Some(f) = step.findings {
            local.push([f.execution.as_str(), f.outcome.as_str()]);
        }
        match step.decision {
            Decision::Next(_) => continue,
            Decision::Ask(reason) => {
                resource.receive(
                    at,
                    Role::Provider,
                    key,
                    &Event::Ask(Ask {
                        request: 1,
                        reason: id(reason.as_str()),
                        until_ns: 30 * MS,
                    }),
                )?;
            }
            Decision::Finish => {
                resource.receive(at, Role::Provider, key, &Event::Finish)?;
                if let Some((part, height)) = case.station {
                    // The station is a separate observer. No exit evidence is supplied.
                    let inspected = 13 * MS;
                    let effect = Effect {
                        stamp: stamp(inspected),
                        proof: 1,
                        exited: false,
                    };
                    resource.receive(inspected, Role::Observer, key, &Event::Effect(effect))?;
                    let target = if part == key.task.as_str() && (23..=27).contains(&height) {
                        Grade::Pass
                    } else {
                        Grade::Fail
                    };
                    // In these fixtures the two independent constraint and
                    // history checks are fixed to pass, not learned by the skill.
                    let a = Assessment {
                        proof: 1,
                        criterion: resource.profile().skill.criterion,
                        goal: key.task,
                        target,
                        constraints: Grade::Pass,
                        history: Grade::Pass,
                    };
                    resource.receive(inspected, Role::Verifier, key, &Event::Verify(a))?;
                }
            }
            _ => return Err(Error::WrongPhase),
        }
        break;
    }
    let status = resource.status();
    println!(
        "{}",
        json!({"case":case.name,"writes":writes,"checks":local,
        "local":machine.state().as_str(),"help":resource.help().map(|h|h.request.reason.as_str().to_owned()),
        "task":status.outcome.as_str(),"phase":status.phase.as_str()})
    );
    Ok(())
}

fn main() -> Check {
    let mut bytes = include_bytes!("../../../examples/routines/confirmed.json").to_vec();
    let pin = std::array::from_fn(|i| u8::from_str_radix(&PIN[2 * i..2 * i + 2], 16).unwrap());
    let library =
        Library::load(&mut bytes, &pin, &mut Names::default()).ok_or(Error::InvalidProfile)?;
    let table = library.table();
    let yes = [Some(25), Some(51), Some(24)];
    for (name, lift, station) in [
        ("stalled", [Some(0), Some(0), Some(0)], None),
        ("empty", [Some(25), Some(0), Some(0)], None),
        ("missing", [Some(25), Some(51), None], None),
        ("conflict", [Some(25), Some(51), Some(0)], None),
        ("unverified", yes, None),
        ("wrong_part", yes, Some(("part17", 24))),
        ("slip", yes, Some(("part42", 0))),
        ("held", yes, Some(("part42", 24))),
    ] {
        replay(
            &table,
            Case {
                name,
                lift,
                station,
            },
        )?;
    }
    Ok(())
}
