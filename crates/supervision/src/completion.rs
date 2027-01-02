//! Completion 1. A verifier grades the original subjects, never the scheduler's
//! remaining candidates. No result here closes a task or releases a resource.

use crate::{Claim, Reading, Sources};
use weftlark::{
    Assessment, Audit, Error, Event, Grade, Id, MAX_TIME, Platform, Resource, Role, Storage,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TargetScope {
    /// The order names a nonempty set of subjects.
    Named,
    /// All subjects in the agreed domain at the agreed reference time.
    Survey { allow_empty: bool },
}

/// A verifier-owned snapshot. `claim.subject` names the immutable scope,
/// including membership and the inclusion rule. Bind the other fields to
/// the current accepted effect and the independent target predicate.
/// Sort all slices strictly by local Id using a single receiver-owned table.
#[derive(Debug, Clone, Copy)]
pub struct Completion<'a> {
    claim: Claim,
    scope: TargetScope,
    subjects: &'a [Id],
    ttl_ns: u64,
}

/// One identified member of the scope. Use the earliest exclusive expiry
/// of its evidence. Omit an unresolved member's reading or use Unknown.
#[derive(Debug, Clone, Copy)]
pub struct Finding {
    pub subject: Id,
    pub grade: Grade,
    pub until_ns: u64,
}

/// A positive witness of exhaustive coverage, independently bound to the
/// exact set found. Supply None if coverage or continuity is unproved.
#[derive(Debug, Clone, Copy)]
pub struct Inventory<'a> {
    pub subjects: &'a [Id],
    pub until_ns: u64,
}

/// Verifier inputs for a single immediate C4 check. The target must be
/// recomputed from the original evidence. Supply the other grades separately.
#[derive(Debug)]
pub struct Verification<'a> {
    pub control: Sources<'a>,
    pub findings: &'a [Reading<'a, Finding>],
    pub inventory: Option<&'a Reading<'a, Inventory<'a>>>,
    pub constraints: Grade,
    pub history: Grade,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Basis {
    Named,
    Confirmed,
    Unproved,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[must_use]
pub struct CompletionReport {
    pub target: Grade,
    pub basis: Basis,
    pub passed: usize,
    pub failed: usize,
    pub unknown: usize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CompletionError {
    InvalidClaim,
    InvalidRoster,
    /// A duplicate, out-of-order or unrelated finding. Do not retry with
    /// only the favourable subset. Reconcile the original records.
    InvalidFindings,
    /// Different delegation, lifetime, proof number or sampling interval.
    WrongSnapshot,
    /// Base C4 rejected the verification.
    Gate(Error),
}

impl<'a> Completion<'a> {
    /// Freeze the independently obtained order and the claim for this proof.
    /// Do not replace this roster with the objects still visible to a skill.
    pub fn new(
        claim: Claim,
        scope: TargetScope,
        subjects: &'a [Id],
        ttl_ns: u64,
    ) -> Result<Self, CompletionError> {
        if !claim.valid() || !(1..=MAX_TIME).contains(&ttl_ns) {
            return Err(CompletionError::InvalidClaim);
        }
        if (scope == TargetScope::Named && subjects.is_empty())
            || !subjects.iter().all(Id::valid)
            || subjects.windows(2).any(|pair| pair[0] >= pair[1])
        {
            return Err(CompletionError::InvalidRoster);
        }
        Ok(Self {
            claim,
            scope,
            subjects,
            ttl_ns,
        })
    }

    /// Compute only the C4 target item at the actual check time. The caller
    /// authenticates the order, original observations, derivations, capture
    /// times and continued validity through this common snapshot. Recheck on
    /// change. Never transfer a report to another proof or later time.
    ///
    /// Walk the roster and findings once without allocation. Source checks
    /// additionally compare each reading's roots with the control roots.
    /// Keep large reviews outside the control callback.
    pub fn review(
        &self,
        now_ns: u64,
        control: Sources<'_>,
        findings: &[Reading<'_, Finding>],
        inventory: Option<&Reading<'_, Inventory<'_>>>,
    ) -> Result<CompletionReport, CompletionError> {
        if now_ns > MAX_TIME {
            return Err(CompletionError::InvalidClaim);
        }

        let s = self.claim.stamp;
        // The validated timestamp and lifetime each fit in i64::MAX.
        let fresh =
            s.sampled_ns + s.error_ns <= now_ns && now_ns < s.sampled_ns - s.error_ns + self.ttl_ns;
        let current = |until| fresh && now_ns < until && until <= MAX_TIME;
        let (basis, mut target) = match self.scope {
            TargetScope::Named => (Basis::Named, Grade::Pass),
            TargetScope::Survey { allow_empty } => {
                let covered = inventory.is_some_and(|record| {
                    current(record.value.until_ns)
                        && record.value.subjects == self.subjects
                        && self.claim.grade(control, record, |_| Grade::Pass) == Ok(Grade::Pass)
                });
                if !covered {
                    (Basis::Unproved, Grade::Unknown)
                } else if self.subjects.is_empty() && !allow_empty {
                    (Basis::Confirmed, Grade::Fail)
                } else {
                    (Basis::Confirmed, Grade::Pass)
                }
            }
        };
        let (mut passed, mut failed, mut unknown) = (0, 0, 0);
        let mut records = findings.iter().peekable();
        for subject in self.subjects {
            let grade = records
                .next_if(|r| r.value.subject == *subject)
                .filter(|r| current(r.value.until_ns))
                .and_then(|r| self.claim.grade(control, r, |v| v.grade).ok())
                .unwrap_or(Grade::Unknown);
            match grade {
                Grade::Pass => passed += 1,
                Grade::Fail => failed += 1,
                Grade::Unknown => unknown += 1,
            }
            target = target.and(grade);
        }
        if records.next().is_some() {
            return Err(CompletionError::InvalidFindings);
        }
        Ok(CompletionReport {
            target,
            basis,
            passed,
            failed,
            unknown,
        })
    }

    /// For the authorized verifier only. Regrade and submit at one serialized
    /// resource timestamp. No cached target is accepted. The host accounts for
    /// acquisition and processing latency and must still tick on local errors.
    /// On success check resource.status() for the outcome and occupancy.
    pub fn verify<S: Storage, P: Platform<S>, A: Audit<S>>(
        &self,
        resource: &mut Resource<P, A, S>,
        now_ns: u64,
        inputs: Verification<'_>,
    ) -> Result<CompletionReport, CompletionError> {
        let c = self.claim;
        if resource.key() != c.key
            || resource.profile().ttl_ns != self.ttl_ns
            || resource
                .latest_effect()
                .is_none_or(|e| e.proof != c.proof || e.stamp != c.stamp)
        {
            return Err(CompletionError::WrongSnapshot);
        }
        let report = self.review(now_ns, inputs.control, inputs.findings, inputs.inventory)?;
        let assessment = Assessment {
            proof: c.proof,
            criterion: c.criterion,
            goal: c.goal,
            target: report.target,
            constraints: inputs.constraints,
            history: inputs.history,
        };
        resource
            .receive(now_ns, Role::Verifier, c.key, &Event::Verify(assessment))
            .map_err(CompletionError::Gate)?;
        Ok(report)
    }
}
