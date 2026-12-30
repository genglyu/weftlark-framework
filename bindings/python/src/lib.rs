//! Trusted, synchronous, simulation-only binding. No device driver, network,
//! solver or sensor code. Parse the installation once, outside stepping.
#![forbid(unsafe_code)]
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBool, PyInt, PyList},
};
use weftlark::*;
use weftlark_wire::{Names, lock, parse};
mod discovery;

// Commit means dispatch into the single Python adapter's mailbox. The adapter
// must acknowledge separately, after applying the command to the simulator.
struct Mailbox;
impl Platform<Dynamic> for Mailbox {
    fn try_write(&mut self, _: Write<Dynamic>) -> bool {
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}
fn refused(error: impl core::fmt::Display) -> PyErr {
    PyValueError::new_err(error.to_string())
}
fn vector(items: &Bound<'_, PyList>) -> PyResult<Shared<i32>> {
    let mut values = Vec::with_capacity(items.len());
    for v in items.iter() {
        if !v.is_exact_instance_of::<PyInt>() {
            return Err(refused(Error::InvalidEvent));
        }
        values.push(v.extract().map_err(|_| refused(Error::InvalidEvent))?);
    }
    Ok(values.into())
}
fn grade(s: &str) -> PyResult<Grade> {
    match s {
        "pass" => Ok(Grade::Pass),
        "fail" => Ok(Grade::Fail),
        "unknown" => Ok(Grade::Unknown),
        _ => Err(refused(Error::InvalidEvent)),
    }
}

#[pyclass(module = "_weftlark")]
struct Simulation {
    endpoint: Endpoint<Mailbox, (), Dynamic>,
    names: Names,
    key: Key,
    goal: Id,
    outstanding: Option<u32>,
}
impl Simulation {
    fn stamp(&self, sampled_ns: u64, error_ns: u64) -> Stamp {
        let p = self.endpoint.resource().profile();
        Stamp {
            clock: p.clock,
            context: p.context,
            sampled_ns,
            error_ns,
        }
    }
    fn send(&mut self, now: u64, event: Event<Dynamic>) -> PyResult<Option<Write<Dynamic>>> {
        let scope = self.endpoint.scope();
        let by = event.role();
        let source = match by {
            Role::Observer => Source::Measurement,
            Role::Device => Source::Receipt,
            Role::Advisor => Source::Forecast,
            Role::Verifier => Source::Assessment,
            Role::Platform | Role::Issuer | Role::Provider | Role::Writer => Source::Local,
        };
        let route = Route {
            binding_id: self.endpoint.binding_id(),
            origin: Origin {
                world: World::Simulation,
                run: scope.run(),
                source,
            },
            by,
        };
        self.endpoint
            .deliver(route, self.key, &event, || now)
            .map_err(refused)
    }
}

#[pymethods]
impl Simulation {
    /// The loader has already consumed this archive reservation. Installation
    /// checks content consistency but supplies no authentication on its own.
    #[new]
    fn new(record: &[u8], task: &str, generation: u32, goal: &str) -> PyResult<Self> {
        let mut names = Names::default();
        let v = parse::parse(&mut record.to_vec()).ok_or_else(|| refused("invalid_lock"))?;
        let install = lock::preflight(&v, &mut names).map_err(refused)?;
        if install.scope.world() != World::Simulation {
            return Err(refused(Error::WrongWorld));
        }
        let key = Key {
            resource: install.profile.resource,
            task: names.intern(task).map_err(refused)?,
            generation,
        };
        let goal = names.intern(goal).map_err(refused)?;
        let endpoint = install.open(Mailbox).map_err(refused)?;
        Ok(Self {
            endpoint,
            names,
            key,
            goal,
            outstanding: None,
        })
    }

    #[getter]
    fn binding(&self) -> String {
        lock::hex(&self.endpoint.binding_id())
    }
    #[getter]
    fn status(&self) -> (&'static str, &'static str, &'static str) {
        let s = self.endpoint.resource().status();
        (s.phase.as_str(), s.cause.as_str(), s.outcome.as_str())
    }
    #[getter]
    fn outstanding(&self) -> Option<u32> {
        self.outstanding
    }

    fn delegate(
        &mut self,
        now: u64,
        deadline_ns: u64,
        lower: &Bound<'_, PyList>,
        upper: &Bound<'_, PyList>,
    ) -> PyResult<()> {
        let p = self.endpoint.resource().profile();
        let g = Grant {
            profile: p.profile,
            epoch: p.epoch,
            context: p.context,
            skill: p.skill,
            goal: self.goal,
            deadline_ns,
            lower: vector(lower)?,
            upper: vector(upper)?,
        };
        self.send(now, Event::Delegate(g)).map(drop)
    }
    fn tick(&mut self, now: u64) -> PyResult<()> {
        self.endpoint.tick(now).map_err(refused)
    }
    fn observe(
        &mut self,
        now: u64,
        sample: u32,
        sampled_ns: u64,
        error_ns: u64,
        clear: &Bound<'_, PyBool>,
        values: &Bound<'_, PyList>,
    ) -> PyResult<()> {
        let o = Observe {
            stamp: self.stamp(sampled_ns, error_ns),
            sample,
            clear: clear.is_true(),
            values: vector(values)?,
        };
        self.send(now, Event::Observe(o)).map(drop)
    }
    fn propose(
        &mut self,
        now: u64,
        seq: u32,
        sample: u32,
        expires_ns: u64,
        values: &Bound<'_, PyList>,
    ) -> PyResult<()> {
        self.send(
            now,
            Event::Propose(Proposal {
                seq,
                sample,
                expires_ns,
                values: vector(values)?,
            }),
        )
        .map(drop)
    }
    fn commit(&mut self, now: u64, seq: u32) -> PyResult<(Vec<i32>, u64)> {
        if self.outstanding.is_some() {
            return Err(refused("unconfirmed_dispatch"));
        }
        let w = self
            .send(now, Event::Commit(seq))?
            .ok_or_else(|| refused(Error::NoDispatch))?;
        self.outstanding = Some(w.seq);
        Ok((w.values.as_slice().to_vec(), w.ends_ns))
    }
    fn ack(&mut self, now: u64, seq: u32) -> PyResult<()> {
        if self.outstanding != Some(seq) {
            return Err(refused(Error::NoDispatch));
        }
        self.send(now, Event::Ack(seq))?;
        self.outstanding = None;
        Ok(())
    }
    fn ask(&mut self, now: u64, request: u32, reason: &str, until_ns: u64) -> PyResult<()> {
        let reason = self.names.intern(reason).map_err(refused)?;
        self.send(
            now,
            Event::Ask(Ask {
                request,
                reason,
                until_ns,
            }),
        )
        .map(drop)
    }
    fn advise(&mut self, now: u64, request: u32, hint: &str) -> PyResult<()> {
        let hint = self.names.intern(hint).map_err(refused)?;
        let context = self.endpoint.resource().profile().context;
        self.send(
            now,
            Event::Advise(Advice {
                request,
                hint,
                context,
                goal: self.goal,
            }),
        )
        .map(drop)
    }
    fn resume(&mut self, now: u64, request: u32, sample: u32) -> PyResult<()> {
        self.send(now, Event::Resume(Resume { request, sample }))
            .map(drop)
    }
    fn veto(&mut self, now: u64) -> PyResult<()> {
        self.send(now, Event::Veto(true)).map(drop)
    }
    fn revoke(&mut self, now: u64) -> PyResult<()> {
        self.send(now, Event::Revoke).map(drop)
    }
    fn finish(&mut self, now: u64) -> PyResult<()> {
        if self.outstanding.is_some() {
            return Err(refused("unconfirmed_dispatch"));
        }
        self.send(now, Event::Finish).map(drop)
    }
    fn effect(
        &mut self,
        now: u64,
        proof: u32,
        sampled_ns: u64,
        error_ns: u64,
        exited: &Bound<'_, PyBool>,
    ) -> PyResult<()> {
        if self.outstanding.is_some() {
            return Err(refused("unconfirmed_dispatch"));
        }
        self.send(
            now,
            Event::Effect(Effect {
                proof,
                stamp: self.stamp(sampled_ns, error_ns),
                exited: exited.is_true(),
            }),
        )
        .map(drop)
    }
    fn verify(
        &mut self,
        now: u64,
        proof: u32,
        target: &str,
        constraints: &str,
        history: &str,
    ) -> PyResult<()> {
        let criterion = self.endpoint.resource().profile().skill.criterion;
        self.send(
            now,
            Event::Verify(Assessment {
                proof,
                goal: self.goal,
                criterion,
                target: grade(target)?,
                constraints: grade(constraints)?,
                history: grade(history)?,
            }),
        )
        .map(drop)
    }
    fn exit(&mut self, now: u64, proof: u32) -> PyResult<()> {
        self.send(now, Event::Exit(proof)).map(drop)
    }
}

/// Compare a single immutable prediction packet outside the control path.
/// The caller owns the active ID, observation source and clock.
#[pyfunction]
fn check_residual(packet: &[u8]) -> PyResult<weftlark_wire::residual::Verdict> {
    weftlark_wire::residual::evaluate(&mut packet.to_vec()).map_err(refused)
}

#[pymodule]
fn _weftlark(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("PROTOCOL", PROTOCOL_VERSION)?;
    m.add_function(wrap_pyfunction!(check_residual, m)?)?;
    m.add_function(wrap_pyfunction!(discovery::resolve_capability, m)?)?;
    m.add_class::<discovery::CapabilityPlan>()?;
    m.add_class::<discovery::DependencyGuard>()?;
    m.add_class::<Simulation>()
}
