//! Hypothesis 1. Assess a single common action across all remaining cases.
//! The receiver authenticates the roster, exclusions, coverage and evidence.
//! No score here can authorize a write, promote a model or grade a real task.

use weftlark::{Grade, Id, MAX_TIME};

/// Intern the full task, clock and epoch in the question. Phase includes the
/// interval being predicted. A change of scope or evidence requires a new key.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Key {
    pub question: Id,
    pub snapshot: Id,
    pub phase: Id,
    pub roster: Id,
}

/// Nonempty axes in strictly increasing local ID order. Map the chosen order
/// to IDs when freezing the roster, before receiving the model results.
#[derive(Clone, Copy, Debug)]
pub struct Plan<'a> {
    pub key: Key,
    pub from_ns: u64,
    pub until_ns: u64,
    /// Evidence that the declared cases cover this question, including
    /// plausible conditions without a working prediction method.
    pub closed: bool,
    pub cases: &'a [Id],
    pub methods: &'a [Id],
    pub actions: &'a [Id],
}

#[derive(Clone, Copy, Debug)]
pub struct Judgment {
    pub action: Id,
    pub grade: Grade,
}

/// A receiver-checked claim for one method in one case. A method can be
/// predictive in one phase while failing to explain an earlier transient.
#[derive(Clone, Copy, Debug)]
pub struct Claim<'a> {
    pub case: Id,
    pub method: Id,
    /// Binds the original inputs, scope, fit interval, independent forecast
    /// checks, costs and option results. A missing computation still has a record.
    pub record: Id,
    pub scope: Grade,
    pub fit: Grade,
    pub prediction: Grade,
    pub judgments: &'a [Judgment],
}

impl Claim<'_> {
    pub fn qualified(&self) -> bool {
        self.scope == Grade::Pass && self.fit == Grade::Pass && self.prediction == Grade::Pass
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Case<'a> {
    pub key: Key,
    pub id: Id,
    /// Only independent evidence excluding this entire case. A failed model,
    /// missing sensor or time limit cannot supply this witness.
    pub excluded_by: Option<Id>,
    pub claims: &'a [Claim<'a>],
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Finding {
    Support,
    Against,
    Conflict,
    Gap,
    Excluded,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Status {
    Empty,
    Conflict,
    Opposed,
    Open,
    Supported,
}

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Counts {
    pub support: usize,
    pub against: usize,
    pub conflict: usize,
    pub gap: usize,
    pub excluded: usize,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Invalid,
    Obsolete,
    Time,
    Matrix,
    Action,
}

fn axis(ids: &[Id]) -> bool {
    !ids.is_empty() && ids.iter().all(Id::valid) && ids.windows(2).all(|w| w[0] < w[1])
}

/// An immutable comparison valid only for the key and instant checked.
/// Revalidate at use. Retain the original evidence and pending obligations.
#[derive(Debug)]
pub struct Review<'a> {
    rows: &'a [Case<'a>],
    column: usize,
    closed: bool,
}

impl<'a> Plan<'a> {
    /// Check the whole matrix, including excluded rows and unused actions,
    /// before exposing any partial result.
    pub fn review(
        &self,
        current: Option<Key>,
        now_ns: u64,
        rows: &'a [Case<'a>],
        action: Id,
    ) -> Result<Review<'a>, Error> {
        let key = self.key;
        if ![key.question, key.snapshot, key.phase, key.roster]
            .iter()
            .all(Id::valid)
            || self.from_ns >= self.until_ns
            || self.until_ns > MAX_TIME
            || !axis(self.cases)
            || !axis(self.methods)
            || !axis(self.actions)
        {
            return Err(Error::Invalid);
        }
        if current != Some(key) {
            return Err(Error::Obsolete);
        }
        if now_ns < self.from_ns || now_ns >= self.until_ns {
            return Err(Error::Time);
        }
        if rows.len() != self.cases.len() {
            return Err(Error::Matrix);
        }
        for (row, &case) in rows.iter().zip(self.cases) {
            if row.id != case
                || row.key != key
                || row.excluded_by.is_some_and(|id| !id.valid())
                || row.claims.len() != self.methods.len()
            {
                return Err(Error::Matrix);
            }
            for (claim, &method) in row.claims.iter().zip(self.methods) {
                if claim.method != method
                    || claim.case != case
                    || !claim.record.valid()
                    || claim.judgments.len() != self.actions.len()
                    || !claim
                        .judgments
                        .iter()
                        .map(|j| j.action)
                        .eq(self.actions.iter().copied())
                {
                    return Err(Error::Matrix);
                }
            }
        }
        Ok(Review {
            rows,
            column: self
                .actions
                .binary_search(&action)
                .map_err(|_| Error::Action)?,
            closed: self.closed,
        })
    }
}

impl Review<'_> {
    /// Preserve each independent case. Replicating a method never outvotes
    /// another qualified method that disagrees on the same commitment.
    pub fn findings(&self) -> impl Iterator<Item = (Id, Finding)> + '_ {
        self.rows.iter().map(|row| {
            if row.excluded_by.is_some() {
                return (row.id, Finding::Excluded);
            }
            let mut yes = false;
            let mut no = false;
            for claim in row.claims.iter().filter(|c| c.qualified()) {
                match claim.judgments[self.column].grade {
                    Grade::Pass => yes = true,
                    Grade::Fail => no = true,
                    Grade::Unknown => {}
                }
            }
            let finding = match (yes, no) {
                (true, false) => Finding::Support,
                (false, true) => Finding::Against,
                (true, true) => Finding::Conflict,
                (false, false) => Finding::Gap,
            };
            (row.id, finding)
        })
    }

    pub fn summarize(&self) -> (Status, Counts) {
        let mut counts = Counts::default();
        for (_, finding) in self.findings() {
            match finding {
                Finding::Support => counts.support += 1,
                Finding::Against => counts.against += 1,
                Finding::Conflict => counts.conflict += 1,
                Finding::Gap => counts.gap += 1,
                Finding::Excluded => counts.excluded += 1,
            }
        }
        let status = if counts.excluded == self.rows.len() {
            Status::Empty
        } else if counts.conflict > 0 {
            Status::Conflict
        } else if counts.against > 0 {
            Status::Opposed
        } else if !self.closed || counts.gap > 0 {
            Status::Open
        } else {
            Status::Supported
        };
        (status, counts)
    }
}

/// One scored run. Model and start IDs must match the predeclared axes.
/// The host authenticates the corresponding trajectory and independent grader.
#[derive(Clone, Copy, Debug)]
pub struct ResultRow {
    pub plan: Id,
    pub start: Id,
    pub version: Id,
    pub run: Id,
    pub truth: Grade,
    pub verdict: Grade,
}

impl ResultRow {
    fn confirmed(&self) -> bool {
        self.truth == Grade::Pass && self.verdict == Grade::Pass
    }
}

/// Offline union of successes across previous versions. No selector is implied.
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Retention {
    pub prior_pass: usize,
    pub new_pass: usize,
    pub rescued: usize,
    pub lost: usize,
    pub lost_to_unknown: usize,
    pub prior_confirmed: usize,
    pub new_confirmed: usize,
    pub added_confirmation: usize,
    pub lost_confirmation: usize,
    pub unresolved_to_pass: usize,
}

#[derive(Clone, Copy, Debug)]
pub struct History<'a> {
    /// Includes the split, exact fixture roster and scoring contract.
    pub plan: Id,
    pub starts: &'a [Id],
    /// The order is frozen before scoring. The last version is the candidate.
    pub versions: &'a [Id],
}

impl History<'_> {
    /// Consume a rectangular start-major stream. Run identity is local to a
    /// start. Reject a missing trial instead of dropping the paired start.
    pub fn compare<'a>(
        &self,
        rows: impl IntoIterator<Item = &'a [ResultRow]>,
    ) -> Result<Retention, Error> {
        if !self.plan.valid()
            || !axis(self.starts)
            || self.versions.len() < 2
            || !axis(self.versions)
        {
            return Err(Error::Invalid);
        }
        let mut rows = rows.into_iter();
        let mut counts = Retention::default();
        for &start in self.starts {
            let group = rows.next().ok_or(Error::Matrix)?;
            if group.len() != self.versions.len() {
                return Err(Error::Matrix);
            }
            for (i, (row, &version)) in group.iter().zip(self.versions).enumerate() {
                if row.plan != self.plan
                    || row.start != start
                    || row.version != version
                    || !row.run.valid()
                    || group[..i].iter().any(|r| r.run == row.run)
                {
                    return Err(Error::Matrix);
                }
            }
            let (new, old) = group.split_last().ok_or(Error::Matrix)?;
            let prior_pass = old.iter().any(|r| r.truth == Grade::Pass);
            let all_failed = old.iter().all(|r| r.truth == Grade::Fail);
            let prior_confirmed = old.iter().any(|r| r.confirmed());
            let new_pass = new.truth == Grade::Pass;
            counts.prior_pass += usize::from(prior_pass);
            counts.new_pass += usize::from(new_pass);
            counts.rescued += usize::from(all_failed && new_pass);
            counts.lost += usize::from(prior_pass && new.truth == Grade::Fail);
            counts.lost_to_unknown += usize::from(prior_pass && new.truth == Grade::Unknown);
            counts.prior_confirmed += usize::from(prior_confirmed);
            counts.new_confirmed += usize::from(new.confirmed());
            counts.added_confirmation += usize::from(!prior_confirmed && new.confirmed());
            counts.lost_confirmation += usize::from(prior_confirmed && !new.confirmed());
            counts.unresolved_to_pass += usize::from(!prior_pass && !all_failed && new_pass);
        }
        if rows.next().is_some() {
            return Err(Error::Matrix);
        }
        Ok(counts)
    }
}
