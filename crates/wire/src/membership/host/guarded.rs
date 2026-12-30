//! Use 2 at the selected Membership / Capability boundary.
//! Inspect and classify the complete path during installation. Real-time
//! review uses the typed core and the authenticated monitor projections.
use super::{Host, Lease, Refusal, SelectedPort};
use crate::Names;
use crate::lock::hex;
use crate::usage::{self, Installation};
use serde_json::Value;
use std::{collections::BTreeMap, sync::Arc};
use weftlark::usage::{
    Actual, Check, Decision, Fact, Guard, GuardEvidence, GuardedAttempt, Report,
};
use weftlark::{Digest, Grade};

mod writer;
pub use writer::{GuardedWriter, WriteAttempt, WriterError};

/// The trusted installer's classification, independent of arriving reports.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PortUse {
    /// The previously acquired data is self-contained. Membership checks,
    /// sample provenance, expiry and all approved guards still apply.
    Snapshot,
    /// This port needs a continuous guard with the given approved contract.
    Live { guard: String, contract: Digest },
}

struct Binding {
    domain: Arc<()>,
    pin: String,
    names: Names,
    tick_ns: u64,
}

/// A passive, single-use installation. Prepare and start outside the deadline
/// path. The C3 owner must still consume each action sequence exactly once.
pub struct PreparedUse {
    binding: Binding,
    target: writer::Target,
    installation: Installation,
    started: bool,
}

/// One candidate tied to the original host and roster, including supervision.
pub struct BoundUse<'a> {
    binding: &'a Binding,
    attempt: GuardedAttempt<'a>,
}

impl<H> Host<H> {
    /// Bind a Use 2 intent to an existing selection. `approved` must come from
    /// the independent local approval of the entire intent. Parse untrusted
    /// input strictly (including duplicate keys) before calling this method.
    ///
    /// This adapter uses the job as the task, and requires the resource to be
    /// held by that job. The approving platform checks the writer for extra
    /// claims, the original grant, and the actual meaning of every contract.
    /// The classifier must cover every selected step. A port directly
    /// claiming the write resource must be live. Classification does no I/O.
    pub fn prepare_use<T>(
        &self,
        lease: &Lease<T>,
        approved: Digest,
        intent: &Value,
        classify: impl FnMut(SelectedPort<'_>) -> Option<PortUse>,
    ) -> Result<PreparedUse, Refusal> {
        self.prepare_guarded(lease, approved, intent, None, classify)
    }

    /// Add an independent task-side start requirement to [`Self::prepare_use`].
    /// Load `starts` from the approved local job and original capture history,
    /// never from the candidate itself. Unknown or conflicting evidence vetoes
    /// installation. The host clock must already cover the required starts.
    /// Keep monitor evidence separate at first use and throughout supervision.
    pub fn prepare_use_with_starts<T>(
        &self,
        lease: &Lease<T>,
        approved: Digest,
        intent: &Value,
        starts: &Value,
        classify: impl FnMut(SelectedPort<'_>) -> Option<PortUse>,
    ) -> Result<PreparedUse, Refusal> {
        self.prepare_guarded(lease, approved, intent, Some(starts), classify)
    }

    fn prepare_guarded<T>(
        &self,
        lease: &Lease<T>,
        approved: Digest,
        intent: &Value,
        starts: Option<&Value>,
        mut classify: impl FnMut(SelectedPort<'_>) -> Option<PortUse>,
    ) -> Result<PreparedUse, Refusal> {
        self.horizon(lease, self.now())?;
        let mut names = Names::default();
        let mut installation =
            usage::intent(intent, &mut names, usage::GUARDED_VERSION).ok_or(Refusal::Invalid)?;
        let window = installation.window;
        let scope = &self.directory.scope;
        let selection = lease.candidate.selection();
        let writer = intent["member"].as_str().ok_or(Refusal::Invalid)?;
        let resource = intent["resource"].as_str().ok_or(Refusal::Invalid)?;
        if approved != window.intent
            || ["run", "clock", "clock_epoch"]
                .iter()
                .any(|&key| intent[key] != scope[key])
            || intent["task"] != lease.job()
            || intent["membership"] != lease.pin()
            || intent["plan"] != selection["plan"]
            || selection["members"].get(writer).is_none()
            || self.owner_of(resource) != Some(lease.job())
            || window.plan_until_ns > lease.candidate.plan_until_ns()
        {
            return Err(Refusal::Changed);
        }
        GuardedAttempt::new(window, &mut installation.rules, &installation.guards)
            .ok_or(Refusal::Invalid)?;
        if let Some(starts) = starts {
            let (verdict, _) =
                usage::check_starts(intent, starts, self.now(), None).ok_or(Refusal::Invalid)?;
            if verdict != Grade::Pass {
                return Err(Refusal::Changed);
            }
        }

        let mut assigned = BTreeMap::new();
        let steps = lease.candidate.plan().record()["steps"]
            .as_array()
            .ok_or(Refusal::Invalid)?;
        for (index, step) in steps.iter().enumerate() {
            let provider = step["provider"].as_str().ok_or(Refusal::Invalid)?;
            let (port, offer) = self.selected_offer(selection, index, provider)?;
            let claims_resource = offer["resources"]
                .as_array()
                .ok_or(Refusal::Invalid)?
                .iter()
                .any(|claim| claim == resource);
            if claims_resource && port.member != writer {
                return Err(Refusal::Changed);
            }
            let PortUse::Live { guard, contract } = classify(port).ok_or(Refusal::Invalid)? else {
                if claims_resource {
                    return Err(Refusal::Invalid);
                }
                continue;
            };
            if guard == "authority"
                || intent["guards"][&guard]["contract"] != hex(&contract)
                || assigned
                    .insert(guard, provider)
                    .is_some_and(|p| p != provider)
            {
                return Err(Refusal::Changed);
            }
        }

        Ok(PreparedUse {
            target: writer::Target::new(intent, selection)?,
            binding: Binding {
                domain: self.domain.clone(),
                pin: lease.pin().to_owned(),
                names,
                tick_ns: window.tick_ns,
            },
            installation,
            started: false,
        })
    }
}

impl PreparedUse {
    /// Pre-bind monitors using the original names and the expected seals.
    pub fn guards(&self) -> impl ExactSizeIterator<Item = (&str, &Guard)> {
        self.installation.guards.iter().map(|g| {
            (
                self.binding
                    .names
                    .resolve(&g.name)
                    .expect("installed guard"),
                g,
            )
        })
    }

    /// Borrow the prepared storage once. Dropping the result never releases a claim.
    pub fn start(&mut self) -> Option<BoundUse<'_>> {
        if std::mem::replace(&mut self.started, true) {
            return None;
        }
        let i = &mut self.installation;
        Some(BoundUse {
            binding: &self.binding,
            attempt: GuardedAttempt::new(i.window, &mut i.rules, &i.guards)?,
        })
    }
}

impl BoundUse<'_> {
    /// Resolve a reported condition, including a long, installation-local name.
    pub fn condition<'a>(&'a self, decision: &'a Decision) -> Option<&'a str> {
        self.binding.names.resolve(decision.condition.as_ref()?)
    }

    fn check_lease<H, T>(
        &mut self,
        host: &Host<H>,
        lease: &Lease<T>,
        check: Check,
        extra: u64,
    ) -> Result<(), Refusal> {
        let result = host.horizon(lease, check.at_ns).and_then(|until| {
            if !Arc::ptr_eq(&self.binding.domain, &host.domain) || self.binding.pin != lease.pin() {
                return Err(Refusal::Changed);
            }
            if check.bound_ns.is_some_and(|bound| {
                check.at_ns.saturating_add(bound).saturating_add(extra) >= until
            }) {
                return Err(Refusal::Membership("expired"));
            }
            Ok(())
        });
        if result.is_err() {
            self.attempt.cancel();
        }
        result
    }

    /// Recheck membership at the final cancellable point. Invoke `ready`
    /// synchronously only on a pass. C3, independent vetoes and the actual
    /// protection through use are still mandatory. A callback result is not
    /// a writer receipt. Never return or cache an executable handle.
    pub fn first<H, T, R>(
        &mut self,
        host: &Host<H>,
        lease: &mut Lease<T>,
        check: Check,
        evidence: impl FnMut(&str) -> Option<GuardEvidence>,
        facts: impl FnMut(&str) -> Option<Fact>,
        ready: impl FnOnce(&mut T) -> R,
    ) -> Result<(Decision, Option<R>), Refusal> {
        let decision = self.review_first(host, lease, check, evidence, facts)?;
        let result = if decision.verdict == Grade::Pass {
            // Evidence callbacks can surface a late conflict on a shared claim.
            self.check_lease(host, lease, check, self.binding.tick_ns)?;
            Some(ready(&mut lease.ports))
        } else {
            None
        };
        Ok((decision, result))
    }

    fn review_first<H, T>(
        &mut self,
        host: &Host<H>,
        lease: &Lease<T>,
        check: Check,
        mut evidence: impl FnMut(&str) -> Option<GuardEvidence>,
        mut facts: impl FnMut(&str) -> Option<Fact>,
    ) -> Result<Decision, Refusal> {
        self.check_lease(host, lease, check, self.binding.tick_ns)?;
        let names = &self.binding.names;
        Ok(self.attempt.first(
            check,
            |id| names.resolve(&id).and_then(&mut evidence),
            |id| names.resolve(&id).and_then(&mut facts),
        ))
    }

    /// Preserve the writer's evidence even on membership or guard refusal.
    pub fn record(&mut self, actual: Option<Actual>) -> Report {
        self.attempt.record(actual)
    }

    /// Supervision cannot write. Poll membership and respect both its deadline
    /// and the decision's exclusive next check, also when messages are silent.
    pub fn watch<H, T>(
        &mut self,
        host: &Host<H>,
        lease: &Lease<T>,
        check: Check,
        mut evidence: impl FnMut(&str) -> Option<GuardEvidence>,
        mut facts: impl FnMut(&str) -> Option<Fact>,
    ) -> Result<Decision, Refusal> {
        self.check_lease(host, lease, check, 0)?;
        let names = &self.binding.names;
        let decision = self.attempt.watch(
            check,
            |id| names.resolve(&id).and_then(&mut evidence),
            |id| names.resolve(&id).and_then(&mut facts),
        );
        if decision.verdict == Grade::Pass {
            self.check_lease(host, lease, check, 0)?;
        }
        Ok(decision)
    }
}
