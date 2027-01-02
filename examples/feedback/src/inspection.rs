//! The simulated station reports position separately from stop and drain.
use crate::{
    Case, GOAL, id,
    plant::{Plant, Port, stamp},
};
use weftlark::*;
use weftlark_supervision::{Claim, Gap, Reading, Sources};

fn grade(pass: bool) -> Grade {
    if pass { Grade::Pass } else { Grade::Fail }
}

const CONTROL: (&str, &str) = ("encoder", "encoder.zero");

fn sources(sensor: &str, zero: &str) -> Sources<'static> {
    Sources {
        sensor: id(sensor),
        calibration: id(zero),
        other_roots: Some(&[]),
    }
}

#[derive(Debug, Default)]
pub struct Inspection {
    pub position: Option<Reading<'static, i32>>,
    pub gap: Option<Gap>,
}

pub fn control_source() -> Sources<'static> {
    sources(CONTROL.0, CONTROL.1)
}

pub(crate) fn inspect<A: Audit>(
    r: &mut Resource<&Port, A>,
    model: &Plant,
    port: &Port,
    now: u64,
) -> Check<Inspection> {
    let mut inspection = Inspection::default();
    let key = r.key();
    if model.case == Case::Missing {
        // No effect record at all. The resource must stay occupied.
        return Ok(inspection);
    }
    let stopped = model.stopped(port);
    let cleared = stopped && !matches!(model.case, Case::Held | Case::JamHeld);
    let effect = Effect {
        stamp: stamp(now),
        proof: 1,
        exited: cleared,
    };
    r.receive(now, Role::Observer, key, &Event::Effect(effect))?;

    if r.status().cause == Cause::Finished {
        let claim = Claim {
            run: id(model.case.name()),
            key,
            goal: id("station47"),
            criterion: r.profile().skill.criterion,
            subject: id("carriage"),
            quantity: id("position"),
            unit: id("mm"),
            proof: effect.proof,
            stamp: effect.stamp,
        };
        // In a real adapter open the capture, check its binding and expand its
        // dependency graph independently. Here the simulator creates that record.
        let control = control_source();
        let scale = sources("scale", "bench.zero");
        let (value, source) = match model.case {
            Case::Same => (model.encoder(), control),
            Case::Calibration => (model.mm + 5, sources("scale", CONTROL.1)),
            Case::Untraced => (
                model.mm,
                Sources {
                    other_roots: None,
                    ..scale
                },
            ),
            _ => (model.mm, scale),
        };
        let reading = Reading {
            claim,
            capture: id("inspection.1"),
            sources: source,
            value,
        };
        let target = claim
            .grade(control, &reading, |x| grade(x.abs_diff(GOAL) <= 1))
            .unwrap_or_else(|reason| {
                inspection.gap = Some(reason);
                Grade::Unknown
            });
        inspection.position = Some(reading);
        r.receive(
            now,
            Role::Verifier,
            key,
            &Event::Verify(Assessment {
                proof: effect.proof,
                criterion: claim.criterion,
                goal: claim.goal,
                target,
                constraints: grade(stopped),
                history: grade(model.in_bounds),
            }),
        )?;
    }
    if cleared {
        r.receive(now, Role::Platform, key, &Event::Exit(effect.proof))?;
    }
    Ok(inspection)
}
