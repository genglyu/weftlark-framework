//! Optional synchronous C3 adapter. The writer owns the endpoint and keeps
//! the ordinary Commit event private, even between consecutive candidates.
use super::{BoundUse, Host, Lease, PreparedUse, Refusal};
use crate::Names;
use crate::lock::manifest_id;
use crate::usage::hash;
use serde_json::{Value, json};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use weftlark::usage::{Actual, Check, Decision, Fact, GuardEvidence, Report};
use weftlark::{
    Audit, Buffer, Digest, Endpoint, Error, Event, Grade, Inline, Key, LocalSkill, MAX_TIME,
    Origin, Phase, Platform, Role, Route, Source, Storage, World, Write,
};

/// These failures are local to the C3 adapter. They do not replace the
/// protocol's separate Use decision, writer evidence or exit accounting.
#[derive(Debug, PartialEq, Eq)]
pub enum WriterError {
    ReservedCommit,
    Changed,
    /// A prior dispatch in this grant was unconfirmed or lost supervision.
    Unresolved,
    OutsideBound,
    WrittenBeforeDispatch,
    WrittenAtOrAfterBarrier,
    Host(Refusal),
    Base(Error),
}
impl From<Error> for WriterError {
    fn from(e: Error) -> Self {
        Self::Base(e)
    }
}
impl From<Refusal> for WriterError {
    fn from(e: Refusal) -> Self {
        Self::Host(e)
    }
}

/// Fields not already fixed by the host domain, lease or Use window.
pub(super) struct Target {
    member: String,
    incarnation: u32,
    pin: Digest,
    resource: String,
    task: String,
    generation: u32,
    epoch: u32,
    seq: u32,
    action: Digest,
}
impl Target {
    pub(super) fn new(intent: &Value, selection: &Value) -> Result<Self, Refusal> {
        // Only called after strict validation of both objects.
        let member = intent["member"].as_str().ok_or(Refusal::Invalid)?;
        let text = |field: &str| {
            intent[field]
                .as_str()
                .map(str::to_owned)
                .ok_or(Refusal::Invalid)
        };
        let number = |v: &Value| v.as_u64().map(|n| n as u32).ok_or(Refusal::Invalid);
        Ok(Self {
            member: member.to_owned(),
            incarnation: number(&selection["members"][member]["incarnation"])?,
            pin: hash(&intent["pin"]).ok_or(Refusal::Invalid)?,
            resource: text("resource")?,
            task: text("task")?,
            generation: number(&intent["generation"])?,
            epoch: number(&intent["epoch"])?,
            seq: number(&intent["seq"])?,
            action: hash(&intent["action"]).ok_or(Refusal::Invalid)?,
        })
    }
}

#[derive(Clone, Copy)]
struct Occupancy {
    key: Key,
    until: u64,
    confirmed: bool,
}

/// One installed member instance and one exclusive receiver. Its only route
/// to a normal write is [`WriteAttempt::commit`]. Keep an independent
/// platform watchdog, including while no attempt is being driven.
pub struct GuardedWriter<P: Platform<S>, A: Audit<S> = (), S: Storage = Inline> {
    domain: Arc<()>,
    isolation: Arc<AtomicBool>,
    member: String,
    incarnation: u32,
    ep: Endpoint<P, A, S>,
    names: Names,
    last: Option<(Key, u32)>,
    unresolved: Option<Key>,
    occupancy: Option<Occupancy>,
    // A reported write with no local dispatch and no trusted timestamp
    // has no usable upper bound, even if a previous action was confirmed.
    untimed: Option<(Key, Digest)>,
}

/// One prechecked candidate. No JSON, hashing or discovery at commit time.
/// Dropping this value discards only its particular uncommitted proposal.
/// It cannot stop a device, certify exit, or release membership claims.
#[must_use]
pub struct WriteAttempt<'a, P: Platform<S>, A: Audit<S> = (), S: Storage = Inline> {
    writer: &'a mut GuardedWriter<P, A, S>,
    bound: BoundUse<'a>,
    key: Key,
    seq: u32,
    sample_until_ns: u64,
    dispatched: Option<u64>,
    next_ns: Option<u64>,
    barrier: Option<u64>,
    reported: bool,
    stopped: bool,
}

impl<H> Host<H> {
    /// Install before delegation, using the same append-only symbol table as
    /// the endpoint. The local platform authenticates the member and device.
    /// Reinstalling the same resource requires a new member incarnation even
    /// if the original writer was dropped. Device aliases remain a platform concern.
    pub fn writer<P: Platform<S>, A: Audit<S>, S: Storage>(
        &mut self,
        member: &str,
        incarnation: u32,
        ep: Endpoint<P, A, S>,
        names: Names,
    ) -> Result<GuardedWriter<P, A, S>, Refusal> {
        let scope = &self.directory.scope;
        let world = match ep.scope().world() {
            World::Physical => "physical",
            World::Simulation => "simulation",
        };
        if !self
            .directory
            .online
            .get(member)
            .is_some_and(|m| !m.draining && m.incarnation == incarnation)
            || ep.draining()
            || ep.resource().status().phase != Phase::Idle
            || scope["world"] != world
            || names.resolve(&ep.scope().run()) != scope["run"].as_str()
            || names.resolve(&ep.resource().profile().clock) != scope["clock"].as_str()
        {
            return Err(Refusal::Changed);
        }
        let resource = names
            .resolve(&ep.resource().profile().resource)
            .ok_or(Refusal::Changed)?;
        if self.isolated(resource) {
            return Err(Refusal::Isolated);
        }
        if !self
            .writers
            .entry(member.to_owned())
            .or_default()
            .insert(resource.to_owned())
        {
            return Err(Refusal::Collision);
        }
        Ok(GuardedWriter {
            domain: self.domain.clone(),
            isolation: self
                .isolation
                .entry(resource.to_owned())
                .or_default()
                .clone(),
            member: member.to_owned(),
            incarnation,
            ep,
            names,
            last: None,
            unresolved: None,
            occupancy: None,
            untimed: None,
        })
    }
}

impl<P: Platform<S>, A: Audit<S>, S: Storage> GuardedWriter<P, A, S> {
    /// An incompatible report arrived after clearance. Replacing a grant
    /// or dropping the writer cannot clear the host's shared veto.
    pub fn isolated(&self) -> bool {
        self.isolation.load(Ordering::Acquire)
    }

    pub fn endpoint(&self) -> &Endpoint<P, A, S> {
        &self.ep
    }

    /// Extend the installation's local name table without replacing it.
    pub fn intern(&mut self, name: &str) -> weftlark::Check<weftlark::Id> {
        self.names.intern(name)
    }

    /// Forward authenticated events. Even an otherwise valid external
    /// `Event::Commit` is reserved for the local, guarded path.
    pub fn deliver(
        &mut self,
        route: Route,
        key: Key,
        event: &Event<S>,
        read_clock: impl FnOnce() -> u64,
    ) -> Result<(), WriterError> {
        if matches!(event, Event::Commit(_)) {
            return Err(WriterError::ReservedCommit);
        }
        if self.isolated()
            && matches!(
                event,
                Event::Delegate(_) | Event::Propose(_) | Event::Resume(_) | Event::Verify(_)
            )
        {
            return Err(WriterError::Unresolved);
        }
        if self.untimed.is_some()
            && matches!(
                event,
                Event::Verify(_) | Event::Exit(_) | Event::Delegate(_)
            )
        {
            return Err(WriterError::Unresolved);
        }
        let occupancy = self.occupancy.filter(|o| o.key == key);
        if matches!(event, Event::Verify(_)) && occupancy.is_some_and(|o| !o.confirmed) {
            return Err(WriterError::Unresolved);
        }
        self.ep.deliver_after(
            route,
            key,
            event,
            occupancy.map_or(0, |o| o.until),
            read_clock,
        )?;
        Ok(())
    }

    /// Supply trustworthy timing for an unexpected, previously untimed
    /// write. Retain the original denial. Only a fresh independent exit
    /// proof can now close the grant. This never grants verification.
    pub fn resolve_write_time(&mut self, actual: Actual) -> Result<(), WriterError> {
        let (key, intent) = self.untimed.ok_or(WriterError::Changed)?;
        let at = actual
            .at_ns
            .filter(|&t| t <= MAX_TIME)
            .ok_or(WriterError::Changed)?;
        if !actual.written || actual.intent != intent || self.ep.resource().key() != key {
            return Err(WriterError::Changed);
        }
        let r = self.ep.resource();
        let end = (at + r.profile().tick_ns).max(r.last_time() + 1);
        if at > r.last_time() {
            self.tick(at)?;
        }
        self.hold_unconfirmed(key, end);
        self.untimed = None;
        Ok(())
    }

    fn hold_unconfirmed(&mut self, key: Key, until: u64) {
        let previous = self.occupancy.filter(|o| o.key == key);
        self.occupancy = Some(Occupancy {
            key,
            until: previous.map_or(until, |o| o.until.max(until)),
            confirmed: false,
        });
        self.unresolved = Some(key);
    }

    pub fn tick(&mut self, now: u64) -> weftlark::Check {
        self.ep.tick(now)
    }

    pub fn step(
        &mut self,
        now: u64,
        key: Key,
        skill: &mut (impl LocalSkill<S> + ?Sized),
    ) -> weftlark::Check {
        if self.isolated() {
            return Err(Error::RetiredBinding);
        }
        self.ep.step(now, key, skill)
    }

    /// Match the approved intent to the exact live proposal outside the
    /// control loop. C3 forbids replacing values under the same key and seq.
    pub fn start<'a>(
        &'a mut self,
        prepared: &'a mut PreparedUse,
    ) -> Result<WriteAttempt<'a, P, A, S>, WriterError> {
        let t = &prepared.target;
        if self.isolated() {
            return Err(WriterError::Unresolved);
        }
        let w = prepared.installation.window;
        let r = self.ep.resource();
        let key = r.key();
        let timing = r.pending_window().ok_or(WriterError::Changed)?;
        let p = r.pending().ok_or(WriterError::Changed)?;
        if self.untimed.is_some() || self.unresolved == Some(key) {
            return Err(WriterError::Unresolved);
        }
        if !Arc::ptr_eq(&self.domain, &prepared.binding.domain)
            || self.member != t.member
            || self.incarnation != t.incarnation
            || self.ep.draining()
            || self.ep.binding_id() != t.pin
            || r.status().phase != Phase::Running
            || self.names.resolve(&key.resource) != Some(&t.resource)
            || self.names.resolve(&key.task) != Some(&t.task)
            || key.generation != t.generation
            || r.profile().epoch != t.epoch
            || p.seq != t.seq
            || self.last == Some((key, p.seq))
            || timing.accepted_ns != w.accepted_ns
            || timing.deadline_ns != w.deadline_ns
            || p.expires_ns != w.expires_ns
            || r.profile().tick_ns != w.tick_ns
            || manifest_id(&json!(p.values.as_slice())) != t.action
        {
            return Err(WriterError::Changed);
        }
        let seq = p.seq;
        let bound = prepared.start().ok_or(WriterError::Changed)?;
        self.last = Some((key, seq));
        Ok(WriteAttempt {
            writer: self,
            bound,
            key,
            seq,
            sample_until_ns: timing.sample_until_ns,
            dispatched: None,
            next_ns: None,
            barrier: None,
            reported: false,
            stopped: false,
        })
    }
}

impl<P: Platform<S>, A: Audit<S>, S: Storage> WriteAttempt<'_, P, A, S> {
    pub fn endpoint(&self) -> &Endpoint<P, A, S> {
        self.writer.endpoint()
    }

    pub fn condition<'a>(&'a self, decision: &'a Decision) -> Option<&'a str> {
        self.bound.condition(decision)
    }

    fn current(&self) -> bool {
        let ep = self.endpoint();
        let r = ep.resource();
        !ep.draining()
            && r.key() == self.key
            && r.status().phase == Phase::Running
            && (self.dispatched.is_some() || r.pending().is_some_and(|p| p.seq == self.seq))
    }

    fn poll<H, T>(
        &mut self,
        host: &Host<H>,
        lease: &Lease<T>,
        now: u64,
    ) -> Result<(), WriterError> {
        // Tick even on an impending guard veto or expiry, but never from
        // a foreign lease or an unpolled timestamp.
        if !Arc::ptr_eq(&self.writer.domain, &host.domain)
            || !Arc::ptr_eq(&lease.candidate.domain, &host.domain)
            || self.bound.binding.pin != lease.pin()
        {
            return Err(Refusal::Changed.into());
        }
        if now != host.now() {
            return Err(Refusal::Clock.into());
        }
        self.writer.tick(now)?;
        Ok(())
    }

    fn cancel(&mut self) {
        self.stopped = true;
        if self.dispatched.is_some() {
            self.writer.unresolved = Some(self.key);
        }
        // A later veto stops future use. Keep the original first decision
        // available for a delayed report about an earlier dispatch.
        if self.dispatched.is_none() || self.reported {
            self.bound.attempt.cancel();
        }
        self.writer.ep.cancel_candidate(self.key, self.seq);
    }

    fn continue_if_covered(&mut self) {
        // Require an additional watch if supervision runs out before
        // the confirmed action has finished, including the boundary.
        if !self.stopped
            && self.writer.occupancy.is_some_and(|o| {
                o.confirmed && o.key == self.key && self.next_ns.is_some_and(|next| o.until < next)
            })
        {
            self.writer.unresolved = None;
        }
    }

    /// Revocations, new observations and other normal events can arrive
    /// between preparation, dispatch, writer evidence and supervision.
    pub fn deliver(
        &mut self,
        route: Route,
        key: Key,
        event: &Event<S>,
        read_clock: impl FnOnce() -> u64,
    ) -> Result<(), WriterError> {
        // The endpoint can enter retirement before a platform callback
        // unwinds. Make the provisional stop visible *before* that call.
        let prior = (self.stopped, self.barrier, self.writer.unresolved);
        self.stopped = true;
        if self.dispatched.is_some() {
            self.writer.unresolved = Some(self.key);
        }
        let result = self.writer.deliver(route, key, event, || {
            let now = read_clock();
            self.barrier.get_or_insert(now);
            now
        });
        if self.current() {
            (self.stopped, self.barrier, self.writer.unresolved) = prior;
        } else {
            self.cancel();
        }
        result
    }

    /// Check the lease and Use 2 at b. Read the local execution clock again
    /// for the synchronous C3 dispatch at d. The independent platform must
    /// enforce protection through actual use, including any work after d.
    pub fn commit<H, T>(
        &mut self,
        host: &Host<H>,
        lease: &Lease<T>,
        check: Check,
        evidence: impl FnMut(&str) -> Option<GuardEvidence>,
        facts: impl FnMut(&str) -> Option<Fact>,
        read_clock: impl FnOnce() -> u64,
    ) -> Result<(Decision, Option<Write<S>>), WriterError> {
        let result = (|| {
            if self.stopped || self.dispatched.is_some() {
                return Err(WriterError::Changed);
            }
            self.stopped = true;
            let b = check.at_ns;
            self.poll(host, lease, b)?;
            if !self.current() {
                return Err(WriterError::Changed);
            }
            let decision = self
                .bound
                .review_first(host, lease, check, evidence, facts)?;
            if decision.verdict != Grade::Pass {
                return Ok((decision, None));
            }
            // A pass already bounds U + tick by the original deadlines.
            let latest = b + check.bound_ns.ok_or(WriterError::OutsideBound)?;
            if latest + self.bound.binding.tick_ns >= self.sample_until_ns {
                return Err(WriterError::Base(Error::StaleSample));
            }
            let d = read_clock();
            if !(b..=latest).contains(&d) {
                if d > latest && d <= MAX_TIME {
                    self.writer.tick(d)?;
                }
                return Err(WriterError::OutsideBound);
            }
            // A delayed report can isolate a shared resource while collecting
            // facts or reading the clock. Recheck the whole selected route.
            if let Err(e) = self
                .bound
                .check_lease(host, lease, check, self.bound.binding.tick_ns)
            {
                self.writer.tick(d)?;
                return Err(e.into());
            }
            let ep = &mut self.writer.ep;
            let route = Route {
                by: Role::Writer,
                binding_id: ep.binding_id(),
                origin: Origin {
                    world: ep.scope().world(),
                    run: ep.scope().run(),
                    source: Source::Local,
                },
            };
            // Fail closed even if the caller drops the attempt before
            // recording a receipt, or the platform callback unwinds.
            let pending = self.writer.unresolved.replace(self.key);
            let previous = self.writer.occupancy.replace(Occupancy {
                key: self.key,
                until: latest + self.bound.binding.tick_ns,
                confirmed: false,
            });
            let end = previous
                .filter(|o| o.key == self.key)
                .map_or(0, |o| o.until);
            let write = match ep.deliver_after(route, self.key, &Event::Commit(self.seq), end, || d)
            {
                Ok(Some(write)) => write,
                Ok(None) => return Err(WriterError::Changed),
                Err(e) => {
                    // The base API guarantees no write for a returned error.
                    self.writer.unresolved = pending;
                    self.writer.occupancy = previous;
                    return Err(e.into());
                }
            };
            self.dispatched = Some(write.starts_ns);
            self.next_ns = decision.next_ns;
            self.stopped = false;
            Ok((decision, Some(write)))
        })();
        if !matches!(result, Ok((_, Some(_)))) {
            self.cancel();
        }
        result
    }

    /// Independent writer evidence is required even for a successful C3
    /// dispatch. Preserve an inconsistent written record as a local error.
    pub fn record(&mut self, actual: Option<Actual>) -> Result<Report, WriterError> {
        if self.dispatched.is_none() {
            // A monitor, clock or platform callback may have unwound
            // after Use passed but before C3 returned a dispatch.
            self.bound.attempt.cancel();
        }
        let report = self.bound.record(actual);
        self.reported = true;
        if let Some(actual) = actual.filter(|_| report.state == "written") {
            let resource = self.endpoint().resource();
            let exited = resource.key() != self.key || resource.status().phase == Phase::Closed;
            // A second report no longer has the initial decision's phase.
            // Check the actual interval used for clearance independently
            // of the one-shot Use report (which can now only say denied).
            let prior = self.writer.occupancy.filter(|o| o.key == self.key);
            let conflict = self.dispatched.is_none()
                || report.reason == "outside_bound"
                || actual.at_ns.is_some_and(|w| {
                    let end = w.saturating_add(self.bound.binding.tick_ns);
                    self.dispatched.is_some_and(|d| w < d)
                        || self.barrier.is_some_and(|end| w >= end)
                        || prior.is_some_and(|o| end > o.until || (o.confirmed && end != o.until))
                });
            if exited && conflict {
                // The old grant is no longer an effective place to veto.
                // Also stop selected paths using this resource in this host.
                self.writer.isolation.store(true, Ordering::Release);
            }
            if let Some(w) = actual.at_ns {
                let until = w.saturating_add(self.bound.binding.tick_ns);
                // An unexpected write can only extend the outstanding interval.
                self.writer.hold_unconfirmed(self.key, until);
                let Some(d) = self.dispatched else {
                    self.cancel();
                    return Ok(report);
                };
                if w < d {
                    self.cancel();
                    return Err(WriterError::WrittenBeforeDispatch);
                }
                if self.barrier.is_some_and(|end| w >= end) {
                    self.cancel();
                    return Err(WriterError::WrittenAtOrAfterBarrier);
                }
                if report.reason == "confirmed" {
                    // The device can have used the command after C3 dispatched.
                    let resource = self.endpoint().resource();
                    if resource.key() == self.key && w > resource.last_time() {
                        self.writer.tick(w)?;
                    }
                    self.writer.occupancy = Some(Occupancy {
                        key: self.key,
                        until,
                        confirmed: true,
                    });
                    self.continue_if_covered();
                }
            } else if self.dispatched.is_none() {
                self.writer.untimed = Some((self.key, actual.intent));
                self.writer.hold_unconfirmed(self.key, 0);
            }
        }
        if self.stopped || report.reason != "confirmed" {
            self.cancel();
        }
        Ok(report)
    }

    /// Check both the original C3 session and the installed use conditions.
    /// A failed check cannot release resources or issue a new dispatch.
    pub fn watch<H, T>(
        &mut self,
        host: &Host<H>,
        lease: &Lease<T>,
        check: Check,
        evidence: impl FnMut(&str) -> Option<GuardEvidence>,
        facts: impl FnMut(&str) -> Option<Fact>,
    ) -> Result<Decision, WriterError> {
        let result = (|| {
            if self.stopped || !self.reported || self.dispatched.is_none() {
                return Err(WriterError::Changed);
            }
            // Preserve the lock if a monitor unwinds during supervision.
            self.stopped = true;
            self.writer.unresolved = Some(self.key);
            self.poll(host, lease, check.at_ns)?;
            if !self.current() {
                return Err(WriterError::Changed);
            }
            let decision = self.bound.watch(host, lease, check, evidence, facts)?;
            if decision.verdict == Grade::Pass {
                self.stopped = false;
                self.next_ns = decision.next_ns;
                self.continue_if_covered();
            }
            Ok(decision)
        })();
        if !matches!(
            result,
            Ok(Decision {
                verdict: Grade::Pass,
                ..
            })
        ) {
            self.cancel();
        }
        result
    }
}

impl<P: Platform<S>, A: Audit<S>, S: Storage> Drop for WriteAttempt<'_, P, A, S> {
    fn drop(&mut self) {
        self.writer.ep.cancel_candidate(self.key, self.seq);
    }
}
