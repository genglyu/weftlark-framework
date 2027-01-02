use weftlark::{Key, MAX_TIME, Observe, Stamp, Storage, Write};

/// Limits for a serial, one-pulse-at-a-time skill. All three must be positive.
/// Distance is a domain-defined nonnegative cost, smaller is better.
#[derive(Debug, Clone, Copy)]
pub struct Limits {
    /// Cumulative reduction since the last qualifying improvement or baseline.
    /// Smaller reductions accumulate. Backtracking cannot reset the anchor.
    pub improvement: u64,
    pub max_misses: u32,
    pub max_writes: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Progress {
    Ready,
    AwaitingFeedback,
    Stalled,
    BudgetSpent,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WatchError {
    InvalidLimits,
    WrongRun,
    UnexpectedWrite,
    UnexpectedSample,
    UnusableSample,
}

/// Observe only successful commits and fresh, accepted local observations.
/// Each observation can settle at most one completed pulse. Waiting, advice
/// and acks do not reset this monitor. Keep ticking the resource independently.
#[derive(Debug)]
pub struct Watch {
    key: Key,
    limits: Limits,
    anchor: u64,
    ttl_ns: u64,
    observed_at: u64,
    misses: u32,
    writes: u32,
    seq: u32,
    stamp: Stamp,
    sample: u32,
    end: Option<u64>,
}

impl Watch {
    /// Start with a clear, accepted baseline from this delegation. Supply
    /// the bound profile lifetime and the local clock at actual evaluation.
    pub fn new<S: Storage>(
        key: Key,
        initial: &Observe<S>,
        remaining: u64,
        limits: Limits,
        now_ns: u64,
        ttl_ns: u64,
    ) -> Result<Self, WatchError> {
        if limits.improvement == 0
            || limits.max_misses == 0
            || limits.max_writes == 0
            || !(1..=MAX_TIME).contains(&ttl_ns)
        {
            return Err(WatchError::InvalidLimits);
        }
        if !key.task.valid() || !key.resource.valid() || key.generation == 0 {
            return Err(WatchError::WrongRun);
        }
        if !usable(initial, 0, now_ns, ttl_ns) {
            return Err(WatchError::UnusableSample);
        }
        Ok(Self {
            key,
            limits,
            anchor: remaining,
            ttl_ns,
            observed_at: now_ns,
            misses: 0,
            writes: 0,
            seq: 0,
            stamp: initial.stamp,
            sample: initial.sample,
            end: None,
        })
    }

    /// Check before each possible commit. Never grant a write based on this
    /// alone. A final observation may still allow finishing at the budget.
    pub fn state(&self) -> Progress {
        if self.end.is_some() {
            Progress::AwaitingFeedback
        } else if self.misses >= self.limits.max_misses {
            Progress::Stalled
        } else if self.writes >= self.limits.max_writes {
            Progress::BudgetSpent
        } else {
            Progress::Ready
        }
    }

    /// Record the actual Write returned by the gate, never a pending proposal.
    /// On a bookkeeping error the write may already be in flight. Reconcile it.
    pub fn committed<S: Storage>(&mut self, write: &Write<S>) -> Result<(), WatchError> {
        if write.key != self.key {
            return Err(WatchError::WrongRun);
        }
        if self.state() != Progress::Ready
            || write.seq <= self.seq
            || write.starts_ns < self.observed_at
            || write.ends_ns <= write.starts_ns
            || write.ends_ns > MAX_TIME
        {
            return Err(WatchError::UnexpectedWrite);
        }
        self.end = Some(write.ends_ns);
        self.seq = write.seq;
        self.writes += 1;
        Ok(())
    }

    /// Pass the current execution time and the latest accepted sample.
    /// Its earliest possible time must cover the pulse end, and its
    /// lifetime must still be open. Rejected evidence leaves the pulse due.
    pub fn observe<S: Storage>(
        &mut self,
        key: Key,
        observation: &Observe<S>,
        remaining: u64,
        now_ns: u64,
    ) -> Result<Progress, WatchError> {
        let end = self.end.ok_or(WatchError::UnexpectedSample)?;
        let stamp = observation.stamp;
        if key != self.key || stamp.clock != self.stamp.clock || stamp.context != self.stamp.context
        {
            return Err(WatchError::WrongRun);
        }
        if !usable(observation, end, now_ns, self.ttl_ns)
            || observation.sample <= self.sample
            || stamp.sampled_ns <= self.stamp.sampled_ns
        {
            return Err(WatchError::UnusableSample);
        }
        self.end = None;
        self.observed_at = now_ns;
        self.stamp = stamp;
        self.sample = observation.sample;
        if self.anchor.saturating_sub(remaining) >= self.limits.improvement {
            self.anchor = remaining;
            self.misses = 0;
        } else {
            self.misses += 1;
        }
        Ok(self.state())
    }
}

fn usable<S: Storage>(o: &Observe<S>, end: u64, now: u64, ttl: u64) -> bool {
    let s = o.stamp;
    o.sample > 0
        && o.clear
        && s.clock.valid()
        && s.context.valid()
        && now <= MAX_TIME
        && s.sampled_ns <= MAX_TIME
        && s.sampled_ns
            .checked_sub(s.error_ns)
            .is_some_and(|t| t >= end && now < t + ttl)
        && s.sampled_ns
            .checked_add(s.error_ns)
            .is_some_and(|t| t <= now)
}
