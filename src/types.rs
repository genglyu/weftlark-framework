use crate::{Buffer, Inline, Storage, require};
use core::fmt;

/// All times are nanoseconds on the bound execution clock. One spare bit keeps
/// the sum of a timestamp and a duration or uncertainty representable.
pub const MAX_TIME: u64 = i64::MAX as u64;

macro_rules! names {
    ($name:ident { $($variant:ident => $text:literal,)* }) => {
        #[derive(Clone, Copy, Debug, PartialEq, Eq)]
        pub enum $name { $($variant,)* }
        impl $name {
            pub const fn as_str(self) -> &'static str {
                match self { $(Self::$variant => $text,)* }
            }
        }
        impl core::fmt::Display for $name {
            fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
                f.write_str(self.as_str())
            }
        }
    };
}

pub(crate) use names;

// Binding and registry failures are local, never base protocol replies.
names! { Error {
    InvalidEvent => "invalid_event",
    UnsupportedVersion => "unsupported_version",
    Unconfigured => "unconfigured",
    AlreadyConfigured => "already_configured",
    InvalidProfile => "invalid_profile",
    WrongResource => "wrong_resource",
    ClockRegression => "clock_regression",
    WrongRole => "wrong_role",
    Busy => "busy",
    Vetoed => "vetoed",
    WrongEpoch => "wrong_epoch",
    WrongGeneration => "wrong_generation",
    WrongTask => "wrong_task",
    Unsupported => "unsupported",
    WrongContext => "wrong_context",
    WrongGoal => "wrong_goal",
    InvalidWindow => "invalid_window",
    InputCount => "input_count",
    AxisCount => "axis_count",
    OutOfScope => "out_of_scope",
    StepLimit => "step_limit",
    WrongPhase => "wrong_phase",
    WrongRequest => "wrong_request",
    RequestOrder => "request_order",
    UntrustedTime => "untrusted_time",
    UnavailableSample => "unavailable_sample",
    SampleOrder => "sample_order",
    MissingSample => "missing_sample",
    StaleSample => "stale_sample",
    Blocked => "blocked",
    Reobserve => "reobserve",
    SequenceOrder => "sequence_order",
    NoCandidate => "no_candidate",
    Overlap => "overlap",
    WriteFailed => "write_failed",
    NoDispatch => "no_dispatch",
    ProofOrder => "proof_order",
    MissingProof => "missing_proof",
    StaleProof => "stale_proof",
    EarlyProof => "early_proof",
    NotExited => "not_exited",
    AlreadyVerified => "already_verified",
    InvalidScope => "invalid_scope",
    UnsupportedScope => "unsupported_scope",
    WrongWorld => "wrong_world",
    WrongRun => "wrong_run",
    WrongSource => "wrong_source",
    WrongBinding => "wrong_binding",
    RetiredBinding => "retired_binding",
    Capacity => "capacity",
    Duplicate => "duplicate",
    ClockMismatch => "clock_mismatch",
} }

impl core::error::Error for Error {}
pub type Check<T = ()> = Result<T, Error>;

names! { Phase {
    Idle => "idle",
    Running => "running",
    Waiting => "waiting",
    Review => "review",
    Retiring => "retiring",
    Closed => "closed",
} }

impl Phase {
    pub(crate) fn live(self) -> bool {
        matches!(self, Self::Running | Self::Waiting | Self::Review)
    }
}
names! { Cause {
    None => "none",
    Finished => "finished",
    Revoked => "revoked",
    Vetoed => "vetoed",
    Reconnected => "reconnected",
    ContextChanged => "context_changed",
    Expired => "expired",
    HelpExpired => "help_expired",
    WriteFailed => "write_failed",
} }

names! { Outcome {
    Unknown => "unknown",
    Success => "success",
    Failure => "failure",
} }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Status {
    pub generation: u32,
    pub phase: Phase,
    pub cause: Cause,
    pub outcome: Outcome,
}
impl Default for Status {
    fn default() -> Self {
        Self {
            generation: 0,
            phase: Phase::Idle,
            cause: Cause::None,
            outcome: Outcome::Unknown,
        }
    }
}

/// A compact local token or a handle from a receiver-owned symbol table. The default value is empty and invalid where a token is required.
#[derive(Clone, Copy, PartialEq, Eq, Default, Hash, PartialOrd, Ord)]
pub struct Id([u8; 32]);
impl Id {
    pub fn is_token(s: &str) -> bool {
        !s.is_empty()
            && s.bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
    }

    /// Named handles cannot alias a literal. Resolve them through the original table.
    pub fn handle(mut index: usize) -> Self {
        let mut data = [0; 32];
        data[0] = b'@';
        for byte in &mut data[1..] {
            *byte = b'0' + (index % 10) as u8;
            index /= 10;
            if index == 0 {
                break;
            }
        }
        Self(data)
    }
    /// Short names fit directly. Long wire names require a symbol table.
    pub fn new(s: &str) -> Check<Id> {
        require(Self::is_token(s), Error::InvalidEvent)?;
        require(s.len() <= 32, Error::Capacity)?;
        let mut data = [0; 32];
        data[..s.len()].copy_from_slice(s.as_bytes());
        Ok(Id(data))
    }
    pub fn valid(&self) -> bool {
        self.0[0] != 0
    }
    pub fn as_str(&self) -> &str {
        let len = self.0.iter().position(|b| *b == 0).unwrap_or(self.0.len());
        // Only ASCII can enter the fixed storage.
        core::str::from_utf8(&self.0[..len]).unwrap_or_default()
    }
}
impl fmt::Debug for Id {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        self.as_str().fmt(f)
    }
}
impl fmt::Display for Id {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// A numerical input channel, independent of the output axes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Signal {
    pub name: Id,
    pub unit: Id,
}
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Axis {
    pub name: Id,
    pub unit: Id,
    pub min: i32,
    pub max: i32,
    pub max_step: i32,
    pub initial: i32,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Skill {
    pub name: Id,
    pub revision: Id,
    pub mode: Id,
    pub criterion: Id,
}
impl Skill {
    pub fn valid(&self) -> bool {
        self.name.valid() && self.revision.valid() && self.mode.valid() && self.criterion.valid()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Profile<S: Storage = Inline> {
    pub resource: Id,
    pub profile: Id,
    pub clock: Id,
    pub frame: Id,
    pub context: Id,
    pub epoch: u32,
    /// Highest generation already consumed before this instance started.
    pub floor: u32,
    pub skill: Skill,
    pub tick_ns: u64,
    pub ttl_ns: u64,
    pub axes: S::Array<Axis>,
    pub inputs: S::Inputs<Signal>,
}
impl<S: Storage> Profile<S> {
    pub fn well_formed(&self) -> bool {
        self.epoch > 0
            && self.skill.valid()
            && [
                self.resource,
                self.profile,
                self.clock,
                self.frame,
                self.context,
            ]
            .iter()
            .all(Id::valid)
            && self.tick_ns <= MAX_TIME
            && self.ttl_ns <= MAX_TIME
            && self
                .inputs
                .as_slice()
                .iter()
                .all(|i| i.name.valid() && i.unit.valid())
            && !self.axes.is_empty()
            && self
                .axes
                .as_slice()
                .iter()
                .all(|a| a.name.valid() && a.unit.valid() && a.max_step > 0)
    }
    pub fn valid(&self) -> bool {
        let axes = self.axes.as_slice();
        self.well_formed()
            && self.tick_ns > 0
            && self.tick_ns < self.ttl_ns
            && S::unique(self.inputs.as_slice(), |s| s.name)
            && S::unique(axes, |a| a.name)
            && axes
                .iter()
                .all(|a| a.min < a.max && (a.min..=a.max).contains(&a.initial))
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Grant<S: Storage = Inline> {
    pub profile: Id,
    pub epoch: u32,
    pub context: Id,
    pub skill: Skill,
    pub goal: Id,
    pub deadline_ns: u64,
    pub lower: S::Array<i32>,
    pub upper: S::Array<i32>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Stamp {
    pub clock: Id,
    pub context: Id,
    pub sampled_ns: u64,
    pub error_ns: u64,
}
impl Stamp {
    /// Enclose all required sampling intervals after conversion to the same
    /// clock and context. The adapter must also preserve the source identities.
    /// Odd spans expand by 1 ns toward older times if possible. At time zero
    /// the resulting stamp may require waiting an extra nanosecond for delivery.
    pub fn cover(parts: &[Self]) -> Check<Self> {
        let first = *parts.first().ok_or(Error::MissingSample)?;
        let (mut lo, mut hi) = (MAX_TIME, 0);
        for s in parts {
            require(s.valid(), Error::InvalidEvent)?;
            require(s.clock == first.clock, Error::UntrustedTime)?;
            require(s.context == first.context, Error::WrongContext)?;
            require(s.sampled_ns >= s.error_ns, Error::UnavailableSample)?;
            lo = lo.min(s.earliest());
            hi = hi.max(s.sampled_ns + s.error_ns);
        }
        let error_ns = (hi - lo).div_ceil(2);
        let sampled_ns = (hi - error_ns).max(error_ns);
        require(sampled_ns + error_ns <= MAX_TIME, Error::UnavailableSample)?;
        Ok(Self {
            sampled_ns,
            error_ns,
            ..first
        })
    }

    fn valid(&self) -> bool {
        self.clock.valid()
            && self.context.valid()
            && self.sampled_ns <= MAX_TIME
            && self.error_ns <= MAX_TIME
    }

    /// Only for observations or effects that have already passed time validation.
    pub(crate) fn earliest(&self) -> u64 {
        self.sampled_ns - self.error_ns
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Observe<S: Storage = Inline> {
    pub stamp: Stamp,
    pub sample: u32,
    pub clear: bool,
    pub values: S::Inputs<i32>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Proposal<S: Storage = Inline> {
    pub seq: u32,
    pub sample: u32,
    pub expires_ns: u64,
    pub values: S::Array<i32>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Effect {
    pub stamp: Stamp,
    pub proof: u32,
    pub exited: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Key {
    pub resource: Id,
    pub task: Id,
    pub generation: u32,
}
impl Key {
    pub fn resource_only(resource: Id) -> Self {
        Self {
            resource,
            task: Id::default(),
            generation: 0,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Write<S: Storage = Inline> {
    pub key: Key,
    pub seq: u32,
    pub starts_ns: u64,
    pub ends_ns: u64,
    pub values: S::Array<i32>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Grade {
    Pass,
    Fail,
    Unknown,
}

impl Grade {
    /// Conjunction of independent requirements. A known failure survives
    /// missing evidence. Only two positive findings yield a pass.
    #[must_use]
    pub const fn and(self, other: Self) -> Self {
        match (self, other) {
            (Self::Fail, _) | (_, Self::Fail) => Self::Fail,
            (Self::Pass, Self::Pass) => Self::Pass,
            _ => Self::Unknown,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    Issuer,
    Provider,
    Advisor,
    Observer,
    Writer,
    Device,
    Verifier,
    Platform,
}

/// The trusted adapter binds the sender role and supplies the delivery time.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Input {
    pub at_ns: u64,
    pub by: Role,
    pub key: Key,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Ask {
    pub request: u32,
    pub reason: Id,
    pub until_ns: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Advice {
    pub request: u32,
    pub context: Id,
    pub goal: Id,
    pub hint: Id,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Resume {
    pub request: u32,
    pub sample: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Assessment {
    pub proof: u32,
    pub criterion: Id,
    pub goal: Id,
    pub target: Grade,
    pub constraints: Grade,
    pub history: Grade,
}

/// A typed base operation. The configuration step binds a resource separately.
#[derive(Clone, Debug, PartialEq, Eq)]
#[allow(
    clippy::large_enum_variant,
    reason = "fixed storage keeps all events allocation-free"
)]
pub enum Event<S: Storage = Inline> {
    Tick,
    Veto(bool),
    Reconnect(u32),
    Context(Id),
    Delegate(Grant<S>),
    Observe(Observe<S>),
    Ask(Ask),
    Advise(Advice),
    Resume(Resume),
    Propose(Proposal<S>),
    Commit(u32),
    Ack(u32),
    Finish,
    Revoke,
    Effect(Effect),
    Violation(u32),
    Verify(Assessment),
    Exit(u32),
}
impl<S: Storage> Event<S> {
    pub fn role(&self) -> Role {
        use Event::*;
        match self {
            Tick | Veto(_) | Reconnect(_) | Context(_) | Exit(_) => Role::Platform,
            Delegate(_) | Revoke => Role::Issuer,
            Observe(_) | Effect(_) => Role::Observer,
            Ask(_) | Resume(_) | Propose(_) | Finish => Role::Provider,
            Advise(_) => Role::Advisor,
            Commit(_) => Role::Writer,
            Ack(_) => Role::Device,
            Verify(_) | Violation(_) => Role::Verifier,
        }
    }
    pub fn resource_only(&self) -> bool {
        matches!(
            self,
            Self::Tick | Self::Veto(_) | Self::Reconnect(_) | Self::Context(_)
        )
    }
    pub(crate) fn valid(&self) -> bool {
        use Event::*;
        match self {
            Delegate(g) => {
                g.profile.valid()
                    && g.epoch > 0
                    && g.context.valid()
                    && g.skill.valid()
                    && g.goal.valid()
                    && g.deadline_ns <= MAX_TIME
                    && !g.lower.is_empty()
                    && !g.upper.is_empty()
            }
            Observe(o) => o.sample > 0 && o.stamp.valid(),
            Ask(a) => a.request > 0 && a.reason.valid() && a.until_ns <= MAX_TIME,
            Advise(a) => a.request > 0 && a.context.valid() && a.goal.valid() && a.hint.valid(),
            Resume(a) => a.request > 0 && a.sample > 0,
            Propose(p) => {
                p.seq > 0 && p.sample > 0 && p.expires_ns <= MAX_TIME && !p.values.is_empty()
            }
            Context(c) => c.valid(),
            Reconnect(x) | Commit(x) | Violation(x) | Exit(x) => *x > 0,
            Effect(e) => e.stamp.valid() && e.proof > 0,
            Verify(a) => a.proof > 0 && a.criterion.valid() && a.goal.valid(),
            Tick | Veto(_) | Ack(_) | Finish | Revoke => true,
        }
    }
}

impl<const N: usize, const M: usize> Copy for Profile<Inline<N, M>> {}

impl<const N: usize, const M: usize> Copy for Grant<Inline<N, M>> {}

impl<const N: usize, const M: usize> Copy for Observe<Inline<N, M>> {}

impl<const N: usize, const M: usize> Copy for Proposal<Inline<N, M>> {}

impl<const N: usize, const M: usize> Copy for Write<Inline<N, M>> {}

impl<const N: usize, const M: usize> Copy for Event<Inline<N, M>> {}
