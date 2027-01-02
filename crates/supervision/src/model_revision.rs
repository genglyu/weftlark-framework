//! Model Revision 1. Restrict adaptive historical reads and compare three
//! deterministic runs per planned start. The host authenticates originals,
//! deadlines, channel meanings, coverage, identity and the shared contract.
//! This module cannot authorize a write, verification, promotion or exit.

use weftlark::{
    Grade, Id, MAX_TIME,
    sensor_view::{Binding, Reading},
};

/// A new question or access policy has its own immutable snapshot.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Key {
    pub question: Id,
    pub model: Id,
    pub snapshot: Id,
    pub source: Binding,
}

#[derive(Clone, Copy, Debug)]
pub struct Plan<'a> {
    pub key: Key,
    pub channels: &'a [Id],
    pub first: u32,
    pub last: u32,
    pub cut_ns: u64,
    pub until_ns: u64,
    pub limit: u32,
    /// Set only by the evaluator. Never expose the arm to the program.
    pub masked: bool,
}

/// Previously released measurements. Delivery to the host must be proven
/// before the cut, even for observations sampled much earlier.
pub struct Frame<'a> {
    pub seq: u32,
    pub sampled_ns: u64,
    pub ready_ns: u64,
    pub readings: &'a [Reading],
}

pub struct History<'a> {
    pub source: Binding,
    pub snapshot: Id,
    pub frames: &'a [Frame<'a>],
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Refusal {
    Invalid,
    History,
    Closed,
    Obsolete,
    Time,
    Budget,
    Outside,
}

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Counts {
    pub queries: u32,
    /// Includes repeats. Distinct evidence requires separate source checks.
    pub delivered: u32,
}

/// Keep this with the trusted host. Bind one callback to the current
/// question, record each call, and drop its answer on any rejection.
pub struct Window<'a> {
    plan: Plan<'a>,
    frames: &'a [Frame<'a>],
    counts: Counts,
    last_ns: u64,
    closed: bool,
}

impl<'a> Window<'a> {
    pub fn open(plan: Plan<'a>, history: History<'a>) -> Result<Self, Refusal> {
        let Key {
            question,
            model,
            snapshot,
            source,
        } = plan.key;
        if ![
            question,
            model,
            snapshot,
            source.run,
            source.view,
            source.epoch,
            source.clock,
        ]
        .iter()
        .all(Id::valid)
            || plan.channels.is_empty()
            || plan
                .channels
                .iter()
                .enumerate()
                .any(|(i, c)| !c.valid() || plan.channels[..i].contains(c))
            || plan.first == 0
            || plan.first > plan.last
            || plan.cut_ns >= plan.until_ns
            || plan.until_ns > MAX_TIME
        {
            return Err(Refusal::Invalid);
        }
        let frames = history.frames;
        if history.source != source
            || history.snapshot != snapshot
            || u32::try_from(frames.len()) != Ok(plan.last - plan.first + 1)
        {
            return Err(Refusal::History);
        }
        for (i, frame) in frames.iter().enumerate() {
            if frame.seq != plan.first + i as u32
                || frame.sampled_ns > frame.ready_ns
                || frame.ready_ns > plan.cut_ns
                || (i != 0
                    && (frame.sampled_ns <= frames[i - 1].sampled_ns
                        || frame.ready_ns < frames[i - 1].ready_ns))
                || frame.readings.len() != plan.channels.len()
                || frame
                    .readings
                    .iter()
                    .zip(plan.channels)
                    .any(|(r, c)| r.name != *c)
            {
                return Err(Refusal::History);
            }
        }
        Ok(Self {
            plan,
            frames,
            counts: Counts::default(),
            last_ns: plan.cut_ns,
            closed: false,
        })
    }

    fn check(&mut self, current: Option<Key>, now_ns: u64) -> Result<(), Refusal> {
        if self.closed {
            return Err(Refusal::Closed);
        }
        // Only a successful read can reopen the stream for the next call.
        self.closed = true;
        if current != Some(self.plan.key) {
            return Err(Refusal::Obsolete);
        }
        if now_ns < self.last_ns || now_ns >= self.plan.until_ns {
            return Err(Refusal::Time);
        }
        self.last_ns = now_ns;
        Ok(())
    }

    /// Return the same absence for missing and withheld measurements.
    /// The full snapshot and treatment identity stay on the host.
    pub fn read(
        &mut self,
        current: Option<Key>,
        now_ns: u64,
        channel: Id,
        seq: u32,
    ) -> Result<Option<i32>, Refusal> {
        self.check(current, now_ns)?;
        if self.counts.queries >= self.plan.limit {
            return Err(Refusal::Budget);
        }
        let column = self
            .plan
            .channels
            .iter()
            .position(|&c| c == channel)
            .ok_or(Refusal::Outside)?;
        let row = seq
            .checked_sub(self.plan.first)
            .and_then(|n| usize::try_from(n).ok())
            .and_then(|i| self.frames.get(i))
            .ok_or(Refusal::Outside)?;
        let value = if self.plan.masked {
            None
        } else {
            row.readings[column].value
        };
        self.counts.queries += 1;
        self.counts.delivered += u32::from(value.is_some());
        self.closed = false;
        Ok(value)
    }

    /// Recheck at answer delivery, including for answers without a read.
    pub fn finish(&mut self, current: Option<Key>, now_ns: u64) -> Result<Counts, Refusal> {
        self.check(current, now_ns)?;
        Ok(self.counts)
    }
}

/// Host-interned request identity across paired runs. Expand to the public
/// history before this query, question ordinal, instrument, time and sequence.
/// Exclude run labels and the answer to this query.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Exchange {
    pub request: Id,
    pub value: Option<i32>,
}

/// Zero-based first nonempty answer, or None when all queries matched and
/// both transcripts were empty of values. Err(i) names the first bad entry.
/// A measured zero is information. Check all withheld answers even after
/// divergence. Further query sequences may depend on the first actual value.
pub fn common_prefix(masked: &[Exchange], revised: &[Exchange]) -> Result<Option<usize>, usize> {
    let mut first = None;
    for i in 0..masked.len().max(revised.len()) {
        let m = masked.get(i);
        let n = revised.get(i);
        if m.is_some_and(|e| !e.request.valid() || e.value.is_some())
            || n.is_some_and(|e| !e.request.valid())
        {
            return Err(i);
        }
        if first.is_none() {
            let (Some(m), Some(n)) = (m, n) else {
                return Err(i);
            };
            if m.request != n.request {
                return Err(i);
            }
            if n.value.is_some() {
                first = Some(i);
            }
        }
    }
    Ok(first)
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Arm {
    Baseline,
    Masked,
    Revised,
}

/// Identity of the world trajectory, independent of run labels and wall time.
/// Expand `path` to the actual commands, measurements and terminal events.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Outcome {
    pub path: Id,
    pub truth: Grade,
    pub verdict: Grade,
}

impl Outcome {
    pub fn confirmed(self) -> bool {
        self.truth == Grade::Pass && self.verdict == Grade::Pass
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Trial {
    /// Binds the split, contract, intervention point, fixed versions and costs.
    pub study: Id,
    pub start: Id,
    pub arm: Arm,
    pub model: Id,
    pub run: Id,
    /// Comparable public history before the first call. None if never called.
    pub first_call: Option<Id>,
    pub calls: u32,
    pub reads: Counts,
    pub outcome: Outcome,
}

pub struct Study<'a> {
    pub id: Id,
    pub baseline: Id,
    pub revised: Id,
    /// Strict local Id order. Preserve the original mapping to the roster.
    pub starts: &'a [Id],
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Plan,
    Missing(Id),
    Extra,
    Binding(Id),
    Opportunity(Id),
    Exposure(Id),
    Divergence(Id),
}

/// Counts for one ordered pair. Unknown truth is neither a rescue nor a loss.
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Change {
    pub rescued: usize,
    pub regressed: usize,
    pub newly_confirmed: usize,
    pub lost_confirmation: usize,
    pub truth_unknown: usize,
}

impl Change {
    fn add(&mut self, old: Outcome, new: Outcome) {
        use Grade::*;
        self.rescued += usize::from((old.truth, new.truth) == (Fail, Pass));
        self.regressed += usize::from((old.truth, new.truth) == (Pass, Fail));
        self.newly_confirmed += usize::from(!old.confirmed() && new.confirmed());
        self.lost_confirmation += usize::from(old.confirmed() && !new.confirmed());
        self.truth_unknown += usize::from(old.truth == Unknown || new.truth == Unknown);
    }
}

const fn index(g: Grade) -> usize {
    match g {
        Grade::Pass => 0,
        Grade::Fail => 1,
        Grade::Unknown => 2,
    }
}

#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub struct Report {
    pub starts: usize,
    pub not_called: usize,
    /// B→N, B→M and M→N respectively.
    pub overall: Change,
    pub masked_change: Change,
    pub added_information: Change,
    /// Index by 4*c(B) + 2*c(M) + c(N). Keep the original triads too.
    pub confirmations: [usize; 8],
    outcomes: [[[usize; 3]; 3]; 3],
}

impl Report {
    pub fn count(&self, arm: Arm, truth: Grade, verdict: Grade) -> usize {
        self.outcomes[arm as usize][index(truth)][index(verdict)]
    }
}

impl Study<'_> {
    /// Compare separate closed loops. Replaying the old future after a
    /// changed command cannot supply a trial. Reject incomplete batches.
    /// First compare the original query logs with [common_prefix], link
    /// each answer to the frozen window and verify the counts. The compact
    /// trial records alone cannot prove that correspondence.
    pub fn compare(&self, rows: impl IntoIterator<Item = [Trial; 3]>) -> Result<Report, Error> {
        if ![self.id, self.baseline, self.revised].iter().all(Id::valid)
            || self.baseline == self.revised
            || self.starts.is_empty()
            || !self.starts.iter().all(Id::valid)
            || !self.starts.windows(2).all(|s| s[0] < s[1])
        {
            return Err(Error::Plan);
        }
        let mut rows = rows.into_iter();
        let mut report = Report::default();
        for &start in self.starts {
            let row = rows.next().ok_or(Error::Missing(start))?;
            let [b, m, n] = row;
            if [b.arm, m.arm, n.arm] != [Arm::Baseline, Arm::Masked, Arm::Revised]
                || [b.model, m.model, n.model] != [self.baseline, self.revised, self.revised]
                || b.run == m.run
                || b.run == n.run
                || m.run == n.run
                || row.iter().any(|r| {
                    r.study != self.id
                        || r.start != start
                        || !r.run.valid()
                        || !r.outcome.path.valid()
                })
            {
                return Err(Error::Binding(start));
            }
            if row.iter().any(|r| {
                r.first_call != b.first_call
                    || r.first_call.is_some_and(|id| !id.valid())
                    || (r.calls == 0) != r.first_call.is_none()
            }) {
                return Err(Error::Opportunity(start));
            }
            if b.reads.queries != 0
                || m.reads.delivered != 0
                || (m.reads.queries == 0) != (n.reads.queries == 0)
                || row.iter().any(|r| {
                    r.reads.delivered > r.reads.queries || (r.calls == 0 && r.reads.queries != 0)
                })
            {
                return Err(Error::Exposure(start));
            }
            if (b.calls == 0 && b.outcome != m.outcome)
                || (n.reads.delivered == 0
                    && (m.calls != n.calls
                        || m.reads.queries != n.reads.queries
                        || m.outcome != n.outcome))
            {
                return Err(Error::Divergence(start));
            }
            report.starts += 1;
            report.not_called += usize::from(b.calls == 0);
            let mut cell = 0;
            for r in row {
                let o = r.outcome;
                cell = cell * 2 + usize::from(o.confirmed());
                report.outcomes[r.arm as usize][index(o.truth)][index(o.verdict)] += 1;
            }
            report.confirmations[cell] += 1;
            report.overall.add(b.outcome, n.outcome);
            report.masked_change.add(b.outcome, m.outcome);
            report.added_information.add(m.outcome, n.outcome);
        }
        if rows.next().is_some() {
            return Err(Error::Extra);
        }
        Ok(report)
    }
}
