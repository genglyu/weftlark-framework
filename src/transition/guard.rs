//! Optional final-writer adapter for a trusted local provider and platform.
use super::{Consult, Decision, Dispatch, Error, Findings, Frame, Inspection, Reply, Window};
use crate::{
    Audit, Digest, Endpoint, Event, Id, Inline, Key, Origin, Phase, Platform, Proposal, Route,
    Source, Status, Storage, Write,
};

/// Trusted material from the loader. The digest covers the full question, including
/// the unique consultation name and the domain contract. No hashing in the loop.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Intent {
    pub id: Digest,
    pub pin: Digest,
    pub run: Id,
    pub key: Key,
    pub clock: Id,
    pub goal: Id,
    pub source: Id,
    pub target: Id,
    pub window: Window,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Branch {
    Maintain,
    Transfer,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GuardError {
    Base(crate::Error),
    Monitor(Error),
    Incompatible,
    ReservedOperation,
    WrongFrame,
    WrongBranch,
    /// Clock fault. This endpoint cannot write again. Trigger out-of-band
    /// protection immediately and obtain fresh timed evidence after the fault.
    BarrierFailed(crate::Error),
}
impl From<crate::Error> for GuardError {
    fn from(e: crate::Error) -> Self {
        Self::Base(e)
    }
}
impl From<Error> for GuardError {
    fn from(e: Error) -> Self {
        Self::Monitor(e)
    }
}

/// A single receiver-owned, non-cloneable consultation. Only the trusted
/// adapter may propose a tagged command or invoke the final write check.
/// Forward external events with their authenticated route. Dropping a live
/// guard requests a veto. Also run an independent platform watchdog: neither
/// Drop nor a working execution clock is guaranteed on process failure.
#[must_use]
pub struct Guard<'a, C: FnMut() -> u64, P: Platform<S>, A: Audit<S> = (), S: Storage = Inline> {
    ep: &'a mut Endpoint<P, A, S>,
    clock: C,
    consult: Consult,
    candidate: Option<(u32, Branch)>,
    dispatched: Option<Dispatch>,
}

impl Intent {
    /// Start on the execution clock, before sending the question. Reject an
    /// incompatible endpoint without installing a new consultation or grant.
    /// Preparation time counts against the first review. A question cannot
    /// predate an intervening endpoint event. Serialize ties at the receiver.
    pub fn bind<C: FnMut() -> u64, P: Platform<S>, A: Audit<S>, S: Storage>(
        self,
        ep: &mut Endpoint<P, A, S>,
        mut clock: C,
    ) -> Result<Guard<'_, C, P, A, S>, GuardError> {
        let w = self.window;
        let consult = w.open(self.id, self.source, self.target)?;
        let last_event = ep.resource().last_time();
        let now = clock();
        ep.tick(now)?;
        let r = ep.resource();
        let p = r.profile();
        if ep.draining()
            || ep.binding_id() != self.pin
            || ep.scope().run() != self.run
            || r.key() != self.key
            || r.status().phase != Phase::Running
            || r.goal() != self.goal
            || r.deadline() != Some(w.deadline_ns)
            || p.clock != self.clock
            || p.tick_ns != w.tick_ns
            || p.ttl_ns != w.ttl_ns
            || r.pending().is_some()
            || !(last_event..=now).contains(&w.opened_ns)
            || now - w.opened_ns > w.review_ns
            || now >= w.until_ns
        {
            return Err(GuardError::Incompatible);
        }
        Ok(Guard {
            ep,
            clock,
            consult,
            candidate: None,
            dispatched: None,
        })
    }
}

impl<C: FnMut() -> u64, P: Platform<S>, A: Audit<S>, S: Storage> Guard<'_, C, P, A, S> {
    pub fn status(&self) -> Status {
        self.ep.resource().status()
    }

    /// If no frame arrives, drive commit with no findings by this time.
    pub fn next_review(&self) -> Option<u64> {
        self.consult.next_review()
    }

    fn active(&self) -> Result<(), GuardError> {
        if self.consult.closed {
            return Err(Error::ClosedTransition.into());
        }
        Ok(())
    }

    /// Deliver measurements, veto, ordinary blocking help, receipts, etc.
    /// A change away from running consumes this consultation even on error.
    pub fn forward(&mut self, route: Route, key: Key, event: &Event<S>) -> Result<(), GuardError> {
        self.active()?;
        if matches!(
            event,
            Event::Propose(_) | Event::Commit(_) | Event::Delegate(_)
        ) {
            return Err(GuardError::ReservedOperation);
        }
        let result = self.ep.deliver(route, key, event, &mut self.clock);
        if self.status().phase != Phase::Running {
            self.consult.closed = true;
        }
        if self.ep.resource().pending().is_none() {
            self.candidate = None;
        }
        result.map(drop).map_err(Into::into)
    }

    fn local(&mut self, at: u64, event: &Event<S>) -> crate::Check<Option<Write<S>>> {
        let scope = self.ep.scope();
        let route = Route {
            binding_id: self.ep.binding_id(),
            origin: Origin {
                world: scope.world(),
                run: scope.run(),
                source: Source::Local,
            },
            by: event.role(),
        };
        self.ep
            .deliver(route, self.ep.resource().key(), event, || at)
    }

    fn stop(&mut self, now: u64) -> Result<(), GuardError> {
        self.consult.closed = true;
        if self.status().phase == Phase::Running
            && let Err(e) = self.local(now, &Event::Veto(true))
        {
            self.ep.disable_writes();
            return Err(GuardError::BarrierFailed(e));
        }
        Ok(())
    }

    /// Abandon this question and ask for platform handling. Do not infer exit.
    pub fn cancel(&mut self) -> Result<(), GuardError> {
        self.active()?;
        let now = (self.clock)();
        self.stop(now)
    }

    /// Stage a command prepared by the installed local provider. The branch
    /// cannot be changed by the writer. A rejected local command ends the trial.
    pub fn propose(&mut self, branch: Branch, proposal: Proposal<S>) -> Result<(), GuardError> {
        self.active()?;
        let seq = proposal.seq;
        let now = (self.clock)();
        if let Err(e) = self.local(now, &Event::Propose(proposal)) {
            self.stop(now)?;
            return Err(e.into());
        }
        self.candidate = Some((seq, branch));
        Ok(())
    }

    /// Choose a branch before preparing a candidate. No time or input is
    /// reserved. Submit the actual reply and findings again at commit.
    pub fn preview(
        &mut self,
        reply: Option<Reply>,
        findings: Option<(u32, Findings)>,
    ) -> Result<Decision, GuardError> {
        self.active()?;
        let now = (self.clock)();
        let input = self.inspection(now, reply, findings)?;
        Ok(self.consult.preview(self.dispatched, input)?)
    }

    /// Inspect and commit at one serialized execution boundary. The caller
    /// supplies a newly received answer and the sample ID behind the findings.
    /// Pass None for absent evidence. A returned write is not a takeover receipt.
    pub fn commit(
        &mut self,
        reply: Option<Reply>,
        findings: Option<(u32, Findings)>,
    ) -> Result<(Decision, Option<Write<S>>), GuardError> {
        self.active()?;
        let now = (self.clock)();
        let result = self.commit_at(now, reply, findings);
        if result.is_err() || matches!(result, Ok((Decision::Protect(_), _))) {
            self.stop(now)?;
        }
        result
    }

    fn inspection(
        &self,
        now: u64,
        reply: Option<Reply>,
        findings: Option<(u32, Findings)>,
    ) -> Result<Inspection, GuardError> {
        let phase = self.status().phase;
        let frame = match findings {
            Some((sample, findings)) if phase == Phase::Running => {
                let o = self
                    .ep
                    .resource()
                    .observation()
                    .filter(|o| o.sample == sample)
                    .ok_or(GuardError::WrongFrame)?;
                Some(Frame {
                    sample,
                    sampled_ns: o.stamp.sampled_ns,
                    error_ns: o.stamp.error_ns,
                    clear: o.clear,
                    findings,
                })
            }
            _ => None,
        };
        Ok(Inspection {
            now_ns: now,
            current: Some(self.consult.id),
            phase,
            reply,
            frame,
        })
    }

    fn commit_at(
        &mut self,
        now: u64,
        reply: Option<Reply>,
        findings: Option<(u32, Findings)>,
    ) -> Result<(Decision, Option<Write<S>>), GuardError> {
        self.ep.tick(now)?;
        let input = self.inspection(now, reply, findings)?;
        let decision = self.consult.assess(self.dispatched, input)?;
        let expected = match decision {
            Decision::Keep(_) => Branch::Maintain,
            Decision::Offer | Decision::Advance(_) => Branch::Transfer,
            Decision::Admit => {
                if self.candidate.is_some() {
                    return Err(GuardError::WrongBranch);
                }
                return Ok((decision, None));
            }
            Decision::Protect(_) | Decision::Inactive => return Ok((decision, None)),
        };
        let (seq, branch) = self.candidate.take().ok_or(crate::Error::NoCandidate)?;
        if branch != expected {
            return Err(GuardError::WrongBranch);
        }
        let write = self.local(now, &Event::Commit(seq))?;
        if expected == Branch::Transfer {
            self.dispatched = write.as_ref().map(|w| Dispatch {
                seq: w.seq,
                starts_ns: w.starts_ns,
                ends_ns: w.ends_ns,
            });
        }
        Ok((decision, write))
    }
}

impl<C: FnMut() -> u64, P: Platform<S>, A: Audit<S>, S: Storage> Drop for Guard<'_, C, P, A, S> {
    fn drop(&mut self) {
        if !self.consult.closed {
            let _ = self.cancel();
        }
    }
}
