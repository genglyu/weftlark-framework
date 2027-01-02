use crate::*;

/// Synchronous execution-side callbacks. Keep both bounded and nonblocking.
pub trait Platform<S: Storage = Inline> {
    /// A false return means that the device was left untouched. A transport
    /// with uncertain delivery must handle that uncertainty at the platform.
    fn try_write(&mut self, command: Write<S>) -> bool;

    /// Apply the domain-specific waiting or retirement response. This callback
    /// alone cannot certify physical exit or successful completion.
    fn barrier(&mut self, key: Key, now_ns: u64, phase: Phase, cause: Cause);
}
impl<S: Storage, T: Platform<S> + ?Sized> Platform<S> for &mut T {
    fn try_write(&mut self, command: Write<S>) -> bool {
        (**self).try_write(command)
    }
    fn barrier(&mut self, key: Key, now_ns: u64, phase: Phase, cause: Cause) {
        (**self).barrier(key, now_ns, phase, cause)
    }
}

/// Optional synchronous audit. Copy to preallocated storage before slow I/O.
/// Each call to [`Resource::receive`], including internal ticks and rejected
/// events, produces one record with the post-event status. The adapter is
/// responsible for raw input, origin, parse errors and dropped records.
pub trait Audit<S: Storage = Inline> {
    /// Called once on successful binding, after validation and before any
    /// events. Capture the initial profile before reconnects can change it.
    fn configured(&mut self, _profile: &Profile<S>) {}

    fn record(
        &mut self,
        input: Input,
        event: &Event<S>,
        status: Status,
        result: &Check<Option<Write<S>>>,
    );
}
impl<S: Storage> Audit<S> for () {
    fn record(&mut self, _: Input, _: &Event<S>, _: Status, _: &Check<Option<Write<S>>>) {}
}
impl<S: Storage, T: Audit<S> + ?Sized> Audit<S> for &mut T {
    fn configured(&mut self, profile: &Profile<S>) {
        (**self).configured(profile)
    }

    fn record(
        &mut self,
        input: Input,
        event: &Event<S>,
        status: Status,
        result: &Check<Option<Write<S>>>,
    ) {
        (**self).record(input, event, status, result)
    }
}

/// A short-lived view of one execution. Even a fresh observation can be blocked.
pub struct Frame<'a, S: Storage = Inline> {
    pub profile: &'a Profile<S>,
    pub key: Key,
    pub grant: &'a Grant<S>,
    /// Last committed values, retained across generations.
    pub previous: &'a S::Array<i32>,
    pub now: u64,
    pub last_seq: u32,
    pub last_request: u32,
    pub observation: Option<&'a Observe<S>>,
    pub advice: Option<&'a Advice>,
}

/// Allowed local decisions. No choice can directly write to the device.
pub enum Choice<S: Storage = Inline> {
    /// No new event. An earlier pending proposal may still be valid.
    None,
    Ask(Ask),
    Resume(Resume),
    Propose(Proposal<S>),
    Finish,
}

impl<S: Storage> Frame<'_, S> {
    /// Build a request for attention without blocking on an advisor.
    ///
    /// Return the resulting choice from [`LocalSkill::decide`] to submit it.
    /// Only acceptance by [`Resource`] cancels the pending proposal and
    /// enters the waiting phase. The host must keep ticking the resource.
    /// A reply needs a fresh local review, and cannot itself issue a write.
    ///
    /// The deadline is absolute and exclusive. Construction failure leaves
    /// the resource unchanged. Choose a local fallback explicitly: returning
    /// [`Choice::None`] could leave an older proposal pending.
    pub fn ask(&self, reason: Id, until_ns: u64) -> Check<Choice<S>> {
        require(self.advice.is_none(), Error::WrongPhase)?;
        require(reason.valid(), Error::InvalidEvent)?;
        require(
            self.now < until_ns && until_ns <= self.grant.deadline_ns && until_ns <= MAX_TIME,
            Error::InvalidWindow,
        )?;
        Ok(Choice::Ask(Ask {
            request: self
                .last_request
                .checked_add(1)
                .ok_or(Error::RequestOrder)?,
            reason,
            until_ns,
        }))
    }
}

pub trait LocalSkill<S: Storage = Inline> {
    fn identity(&self) -> Skill;
    fn decide(&mut self, frame: Frame<'_, S>) -> Choice<S>;
}

/// Snapshot for a single attention request.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Help {
    pub key: Key,
    pub context: Id,
    pub goal: Id,
    pub request: Ask,
}

/// Original C3 deadlines for a pending proposal. Inspecting them cannot
/// refresh the observation or grant. All deadlines are exclusive.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PendingWindow {
    pub accepted_ns: u64,
    pub deadline_ns: u64,
    /// Earliest sampling time plus TTL, before applying the command and
    /// grant limits. The sum fits u64 and can exceed the clock range.
    pub sample_until_ns: u64,
}

#[derive(Default)]
struct Session<S: Storage> {
    status: Status,
    grant: Grant<S>,
    start: u64,
    barrier: u64,
    last_end: u64,
    advised_at: u64,
    proposed: u32,
    dispatched: u32,
    verified: u32,
    proof_at_barrier: u32,
    conclusive: bool,
    observation: Option<Observe<S>>,
    pending: Option<Proposal<S>>,
    question: Ask,
    advice: Option<Advice>,
    effect: Option<Effect>,
}

/// One serialized gate for all generations of a physical resource. The platform
/// must additionally rule out other device aliases or writers in other processes.
///
/// ```compile_fail,E0499
/// use weftlark::{Resource, Platform};
/// fn alias<P: Platform>(r: &mut Resource<P>) {
///     let first = &mut *r;
///     let second = &mut *r;
///     first.tick(10).unwrap();
///     second.tick(11).unwrap();
/// }
/// ```
pub struct Resource<P: Platform<S>, A: Audit<S> = (), S: Storage = Inline> {
    sink: P,
    audit: A,
    profile: Profile<S>,
    key: Key,
    previous: S::Array<i32>,
    now: u64,
    veto: bool,
    s: Session<S>,
}
impl<S: Storage, P: Platform<S>> Resource<P, (), S> {
    pub fn bind(profile: Profile<S>, platform: P) -> Check<Self> {
        Self::bind_with_audit(profile, platform, ())
    }
}
impl<S: Storage, P: Platform<S>, A: Audit<S>> Resource<P, A, S> {
    pub fn bind_with_audit(profile: Profile<S>, sink: P, mut audit: A) -> Check<Self> {
        require(profile.valid(), Error::InvalidProfile)?;
        let initial = S::Array::<i32>::collect(profile.axes.as_slice().iter().map(|a| a.initial))?;
        audit.configured(&profile);
        Ok(Self {
            sink,
            audit,
            key: Key::resource_only(profile.resource),
            profile,
            previous: initial,
            now: 0,
            veto: false,
            s: Session::default(),
        })
    }

    pub fn profile(&self) -> &Profile<S> {
        &self.profile
    }
    pub fn key(&self) -> Key {
        self.key
    }
    pub fn status(&self) -> Status {
        self.s.status
    }
    /// Latest accepted effect of this delegation, for binding an independent
    /// inspection to the same proof and sampling interval. It may already be
    /// stale or predate the last barrier. Verify and Exit retain their guards.
    pub fn latest_effect(&self) -> Option<Effect> {
        self.s.effect
    }
    /// The unconsumed candidate, possibly stale. After a rejected commit
    /// inspect its cause. A new observation clears the candidate. A new
    /// proposal must advance the sequence even if its predecessor never ran.
    /// Only a successful Commit can return a Write.
    pub fn pending(&self) -> Option<&Proposal<S>> {
        self.s.pending.as_ref()
    }
    /// Return the timing evidence attached to the pending proposal. A
    /// proposal can remain pending beyond its usable window. C3 still
    /// rechecks the original observation and all limits at commit.
    pub fn pending_window(&self) -> Option<PendingWindow> {
        let proposal = self.pending()?;
        let obs = self.observation().filter(|o| o.sample == proposal.sample)?;
        Some(PendingWindow {
            accepted_ns: self.s.start,
            deadline_ns: self.s.grant.deadline_ns,
            sample_until_ns: obs.stamp.earliest() + self.profile.ttl_ns,
        })
    }
    pub(crate) fn goal(&self) -> Id {
        self.s.grant.goal
    }
    pub(crate) fn observation(&self) -> Option<&Observe<S>> {
        self.s.observation.as_ref()
    }
    /// Latest execution-side time already applied to this resource.
    /// A late report may describe an earlier event without rewinding it.
    pub fn last_time(&self) -> u64 {
        self.now
    }
    pub(crate) fn discard_candidate(&mut self) {
        self.s.pending = None;
    }
    pub fn help(&self) -> Option<Help> {
        (self.s.status.phase == Phase::Waiting).then_some(Help {
            key: self.key,
            context: self.profile.context,
            goal: self.s.grant.goal,
            request: self.s.question,
        })
    }
    /// Next automatic retirement deadline. Drive [`Self::tick`] even during silence.
    pub fn deadline(&self) -> Option<u64> {
        match self.s.status.phase {
            Phase::Running => Some(self.s.grant.deadline_ns),
            Phase::Waiting | Phase::Review => Some(self.s.question.until_ns),
            _ => None,
        }
    }
    pub fn tick(&mut self, now: u64) -> Check {
        self.receive(
            now,
            Role::Platform,
            Key::resource_only(self.profile.resource),
            &Event::Tick,
        )
        .map(drop)
    }

    fn retire(&mut self, cause: Cause) {
        if self.s.status.phase.live() {
            self.s.status.phase = Phase::Retiring;
            self.s.status.cause = cause;
            self.s.pending = None;
        }
        if self.s.status.phase == Phase::Retiring {
            self.s.barrier = self.now;
            self.s.proof_at_barrier = self.s.effect.map_or(0, |e| e.proof);
            self.sink
                .barrier(self.key, self.now, Phase::Retiring, cause);
        }
    }
    fn advance(&mut self, now: u64) -> Check {
        require(now >= self.now, Error::ClockRegression)?;
        self.now = now;
        match self.s.status.phase {
            Phase::Running if now >= self.s.grant.deadline_ns => self.retire(Cause::Expired),
            Phase::Waiting | Phase::Review if now >= self.s.question.until_ns => {
                self.retire(Cause::HelpExpired)
            }
            _ => {}
        }
        Ok(())
    }
    fn stamp(&self, m: Stamp) -> Check {
        require(m.context == self.profile.context, Error::WrongContext)?;
        require(m.clock == self.profile.clock, Error::UntrustedTime)?;
        require(
            m.sampled_ns >= m.error_ns
                && m.earliest() >= self.s.start
                && m.sampled_ns + m.error_ns <= self.now,
            Error::UnavailableSample,
        )
    }
    fn sample(&self, id: u32, end: u64) -> Check<u64> {
        let o = self
            .s
            .observation
            .as_ref()
            .filter(|o| o.sample == id)
            .ok_or(Error::MissingSample)?;
        let lower = o.stamp.earliest();
        require(end < lower + self.profile.ttl_ns, Error::StaleSample)?;
        require(o.clear, Error::Blocked)?;
        Ok(lower)
    }
    fn candidate(&self, p: &Proposal<S>) -> Check {
        let end = self.now + self.profile.tick_ns;
        let g = &self.s.grant;
        require(
            end < p.expires_ns && p.expires_ns <= g.deadline_ns,
            Error::InvalidWindow,
        )?;
        self.sample(p.sample, end)?;
        require(p.values.len() == self.profile.axes.len(), Error::AxisCount)?;
        for (i, v) in p.values.as_slice().iter().copied().enumerate() {
            require(
                g.lower.as_slice()[i] <= v && v <= g.upper.as_slice()[i],
                Error::OutOfScope,
            )?;
            require(
                v.abs_diff(self.previous.as_slice()[i])
                    <= self.profile.axes.as_slice()[i].max_step as u32,
                Error::StepLimit,
            )?;
        }
        Ok(())
    }
    fn evidence(&self, id: u32, final_after: Option<u64>) -> Check<&Effect> {
        let e = self
            .s
            .effect
            .as_ref()
            .filter(|e| e.proof == id)
            .ok_or(Error::MissingProof)?;
        require(e.stamp.context == self.profile.context, Error::WrongContext)?;
        let lower = e.stamp.earliest();
        require(self.now < lower + self.profile.ttl_ns, Error::StaleProof)?;
        if let Some(end) = final_after {
            require(
                id > self.s.proof_at_barrier && lower >= self.s.barrier.max(end),
                Error::EarlyProof,
            )?;
        }
        Ok(e)
    }
    fn accept(&mut self, key: Key, g: &Grant<S>) -> Check {
        use Phase::*;
        let p = &self.profile;
        require(matches!(self.s.status.phase, Idle | Closed), Error::Busy)?;
        require(!self.veto, Error::Vetoed)?;
        require(g.epoch == p.epoch, Error::WrongEpoch)?;
        require(
            key.generation > p.floor.max(self.key.generation),
            Error::WrongGeneration,
        )?;
        require(
            g.profile == p.profile && g.skill == p.skill,
            Error::Unsupported,
        )?;
        require(g.context == p.context, Error::WrongContext)?;
        require(self.now + p.tick_ns < g.deadline_ns, Error::InvalidWindow)?;
        require(
            g.lower.len() == p.axes.len() && g.upper.len() == p.axes.len(),
            Error::AxisCount,
        )?;
        for (i, a) in p.axes.as_slice().iter().enumerate() {
            require(
                a.min <= g.lower.as_slice()[i]
                    && g.lower.as_slice()[i] <= g.upper.as_slice()[i]
                    && g.upper.as_slice()[i] <= a.max,
                Error::OutOfScope,
            )?;
        }
        self.key = key;
        self.s = Session {
            start: self.now,
            grant: g.clone(),
            status: Status {
                phase: Running,
                generation: key.generation,
                ..Status::default()
            },
            ..Session::default()
        };
        Ok(())
    }
    fn key_check(&self, key: Key) -> Check {
        require(
            key.generation == self.key.generation,
            Error::WrongGeneration,
        )?;
        require(key.task == self.key.task, Error::WrongTask)
    }
    /// Tick first. A skill decision can raise a request or propose a command, never write it.
    /// Inspect the phase after stepping. Waiting needs a reply or timeout.
    /// Review needs a new local observation after advice. A successful step
    /// need not produce a candidate, and Choice::None can leave an old one.
    pub fn step(&mut self, now: u64, key: Key, skill: &mut (impl LocalSkill<S> + ?Sized)) -> Check {
        self.tick(now)?;
        require(self.key.resource == key.resource, Error::WrongResource)?;
        self.key_check(key)?;
        let s = &self.s;
        require(
            matches!(s.status.phase, Phase::Running | Phase::Review),
            Error::WrongPhase,
        )?;
        require(skill.identity() == self.profile.skill, Error::Unsupported)?;
        let choice = skill.decide(Frame {
            profile: &self.profile,
            key,
            grant: &s.grant,
            previous: &self.previous,
            now,
            last_seq: s.proposed,
            last_request: s.question.request,
            observation: s
                .observation
                .as_ref()
                .filter(|o| now < o.stamp.earliest() + self.profile.ttl_ns),
            advice: s.advice.as_ref(),
        });
        let event = match choice {
            Choice::None => return Ok(()),
            Choice::Ask(a) => Event::Ask(a),
            Choice::Resume(r) => Event::Resume(r),
            Choice::Propose(p) => Event::Propose(p),
            Choice::Finish => Event::Finish,
        };
        self.receive(now, Role::Provider, key, &event).map(drop)
    }
    /// Deliver one event. Only a successful commit returns a write.
    /// The role and time must come from trusted execution-side bindings.
    pub fn receive(
        &mut self,
        now: u64,
        by: Role,
        key: Key,
        event: &Event<S>,
    ) -> Check<Option<Write<S>>> {
        self.receive_after(now, by, key, event, 0)
    }

    pub(crate) fn receive_after(
        &mut self,
        now: u64,
        by: Role,
        key: Key,
        event: &Event<S>,
        occupied_until_ns: u64,
    ) -> Check<Option<Write<S>>> {
        let end = self.s.last_end.max(occupied_until_ns);
        let result = self.apply(now, by, key, event, end);
        self.audit.record(
            Input {
                at_ns: now,
                by,
                key,
            },
            event,
            self.s.status,
            &result,
        );
        result
    }
    fn apply(
        &mut self,
        now: u64,
        by: Role,
        key: Key,
        event: &Event<S>,
        previous_end: u64,
    ) -> Check<Option<Write<S>>> {
        use Event::*;
        use Phase::*;
        require(
            now <= MAX_TIME
                && key.resource.valid()
                && event.valid()
                && (event.resource_only() || (key.generation > 0 && key.task.valid())),
            Error::InvalidEvent,
        )?;
        require(key.resource == self.profile.resource, Error::WrongResource)?;
        self.advance(now)?;
        require(by == event.role(), Error::WrongRole)?;
        if !event.resource_only() && !matches!(event, Delegate(_)) {
            self.key_check(key)?;
        }
        let phase = self.s.status.phase;
        match *event {
            Tick => {}
            Veto(active) => {
                self.veto = active;
                if active {
                    self.retire(Cause::Vetoed)
                }
            }
            Reconnect(epoch) => {
                require(epoch > self.profile.epoch, Error::WrongEpoch)?;
                self.profile.epoch = epoch;
                self.retire(Cause::Reconnected);
            }
            Context(c) => {
                if c != self.profile.context {
                    self.profile.context = c;
                    self.retire(Cause::ContextChanged);
                }
            }
            Delegate(ref g) => self.accept(key, g)?,
            Observe(ref o) => {
                require(phase.live(), Error::WrongPhase)?;
                require(
                    o.values.len() == self.profile.inputs.len(),
                    Error::InputCount,
                )?;
                self.stamp(o.stamp)?;
                if let Some(old) = self.s.observation.as_ref() {
                    require(
                        o.sample > old.sample && o.stamp.sampled_ns > old.stamp.sampled_ns,
                        Error::SampleOrder,
                    )?;
                }
                self.s.observation = Some(o.clone());
                self.s.pending = None;
            }
            Ask(q) => {
                let crate::Ask {
                    request: r,
                    until_ns,
                    ..
                } = q;
                require(phase == Running, Error::WrongPhase)?;
                require(r > self.s.question.request, Error::RequestOrder)?;
                require(
                    now < until_ns && until_ns <= self.s.grant.deadline_ns,
                    Error::InvalidWindow,
                )?;
                self.s.question = q;
                self.s.status.phase = Waiting;
                self.s.pending = None;
                self.sink.barrier(self.key, now, Waiting, Cause::None);
            }
            Advise(a) => {
                let Advice {
                    request: r,
                    context,
                    goal,
                    ..
                } = a;
                require(phase == Waiting, Error::WrongPhase)?;
                require(self.s.question.request == r, Error::WrongRequest)?;
                require(context == self.profile.context, Error::WrongContext)?;
                require(goal == self.s.grant.goal, Error::WrongGoal)?;
                self.s.advice = Some(a);
                self.s.advised_at = now;
                self.s.status.phase = Review;
            }
            Resume(crate::Resume { request: r, sample }) => {
                require(phase == Review, Error::WrongPhase)?;
                require(self.s.question.request == r, Error::WrongRequest)?;
                require(
                    self.sample(sample, now)? > self.s.advised_at,
                    Error::Reobserve,
                )?;
                self.s.status.phase = Running;
                self.s.advice = None;
            }
            Propose(ref p) => {
                require(phase == Running, Error::WrongPhase)?;
                require(p.seq > self.s.proposed, Error::SequenceOrder)?;
                self.candidate(p)?;
                self.s.proposed = p.seq;
                self.s.pending = Some(p.clone());
            }
            Commit(seq) => {
                require(phase == Running, Error::WrongPhase)?;
                let p = self
                    .s
                    .pending
                    .as_ref()
                    .filter(|p| p.seq == seq)
                    .ok_or(Error::NoCandidate)?;
                require(now >= previous_end, Error::Overlap)?;
                self.candidate(p)?;
                let w = Write {
                    key,
                    seq,
                    starts_ns: now,
                    ends_ns: now + self.profile.tick_ns,
                    values: p.values.clone(),
                };
                self.s.pending = None;
                if !self.sink.try_write(w.clone()) {
                    self.retire(Cause::WriteFailed);
                    return Err(Error::WriteFailed);
                }
                self.previous = w.values.clone();
                self.s.dispatched = seq;
                self.s.last_end = w.ends_ns;
                return Ok(Some(w));
            }
            Ack(0) => require(phase == Retiring, Error::WrongPhase)?,
            Ack(seq) => require(seq == self.s.dispatched, Error::NoDispatch)?,
            Finish | Revoke => {
                require(phase.live(), Error::WrongPhase)?;
                self.retire(if matches!(event, Finish) {
                    Cause::Finished
                } else {
                    Cause::Revoked
                });
            }
            Effect(e) => {
                self.stamp(e.stamp)?;
                if let Some(old) = self.s.effect.as_ref() {
                    require(
                        e.proof > old.proof && e.stamp.sampled_ns > old.stamp.sampled_ns,
                        Error::ProofOrder,
                    )?;
                }
                self.s.effect = Some(e);
            }
            Violation(proof) => {
                self.evidence(proof, None)?;
                self.s.status.outcome = Outcome::Failure;
            }
            Verify(assessment) => {
                let Assessment {
                    proof,
                    criterion,
                    goal,
                    target,
                    constraints,
                    history,
                } = assessment;
                let grades = [target, constraints, history];
                require(self.s.status.cause == Cause::Finished, Error::WrongPhase)?;
                require(self.s.grant.epoch == self.profile.epoch, Error::WrongEpoch)?;
                require(
                    self.s.grant.context == self.profile.context,
                    Error::WrongContext,
                )?;
                require(
                    criterion == self.profile.skill.criterion,
                    Error::Unsupported,
                )?;
                require(goal == self.s.grant.goal, Error::WrongGoal)?;
                require(self.s.dispatched != 0, Error::NoDispatch)?;
                self.evidence(proof, Some(previous_end))?;
                require(
                    !self.s.conclusive && self.s.verified != proof,
                    Error::AlreadyVerified,
                )?;
                self.s.verified = proof;
                if grades.contains(&Grade::Fail) {
                    self.s.status.outcome = Outcome::Failure;
                    self.s.conclusive = true;
                } else if grades == [Grade::Pass; 3] {
                    if self.s.status.outcome != Outcome::Failure {
                        self.s.status.outcome = Outcome::Success;
                    }
                    self.s.conclusive = true;
                }
            }
            Exit(proof) => {
                require(phase == Retiring, Error::WrongPhase)?;
                require(
                    self.evidence(proof, Some(previous_end))?.exited,
                    Error::NotExited,
                )?;
                self.s.status.phase = Closed;
            }
        }
        Ok(None)
    }
}
