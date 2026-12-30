//! Transport-neutral entry point after a trusted Lock 1 installation check.
use crate::*;

pub const LOCK_VERSION: &str = "1";

/// Opaque content identifiers. Hashing and storing manifests happen off the control path.
pub type Digest = [u8; 32];

/// An immutable installation receipt. Only a trusted loader should supply these fields.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Installation<S: Storage = Inline> {
    pub release_id: Digest,
    pub binding_id: Digest,
    pub scope: Scope,
    pub profile: Profile<S>,
}

/// Receiver-side metadata captured when the channel is bound. Keep the original
/// route on queued events. Never relabel old messages at delivery time.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Route {
    pub binding_id: Digest,
    pub origin: Origin,
    pub by: Role,
}

/// A single receiver with a frozen installation and a local execution clock.
/// The caller still owns device exclusivity and the independent timeout driver.
pub struct Endpoint<P: Platform<S>, A: Audit<S> = (), S: Storage = Inline> {
    binding_id: Digest,
    release_id: Digest,
    scope: Scope,
    draining: bool,
    resource: Resource<P, A, S>,
}

impl<S: Storage> Installation<S> {
    pub fn open<P: Platform<S>>(self, sink: P) -> Check<Endpoint<P, (), S>> {
        self.open_with_audit(sink, ())
    }

    pub fn open_with_audit<P: Platform<S>, A: Audit<S>>(
        self,
        sink: P,
        audit: A,
    ) -> Check<Endpoint<P, A, S>> {
        Ok(Endpoint {
            binding_id: self.binding_id,
            release_id: self.release_id,
            scope: self.scope,
            draining: false,
            resource: Resource::bind_with_audit(self.profile, sink, audit)?,
        })
    }
}

impl<S: Storage, P: Platform<S>, A: Audit<S>> Endpoint<P, A, S> {
    pub fn release_id(&self) -> Digest {
        self.release_id
    }
    pub fn binding_id(&self) -> Digest {
        self.binding_id
    }
    pub fn scope(&self) -> Scope {
        self.scope
    }
    pub fn resource(&self) -> &Resource<P, A, S> {
        &self.resource
    }
    pub fn draining(&self) -> bool {
        self.draining
    }

    /// Abandon just the identified proposal after an additional local veto.
    /// The sequence remains consumed. This cannot dispatch, revoke an
    /// in-flight command, clear a resource or remove a successor's proposal.
    pub fn cancel_candidate(&mut self, key: Key, seq: u32) -> bool {
        if self.resource.key() != key || !self.resource.pending().is_some_and(|p| p.seq == seq) {
            return false;
        }
        self.resource.discard_candidate();
        true
    }

    /// A platform veto could not be timestamped. Disable ordinary writes
    /// without inventing a barrier time or a physical result.
    pub(crate) fn disable_writes(&mut self) {
        self.resource.discard_candidate();
        self.draining = true;
    }

    /// Validate routing before consulting the clock. This never accepts a
    /// sender's claimed arrival time. Record outer refusals at the ingress.
    pub fn deliver(
        &mut self,
        route: Route,
        key: Key,
        event: &Event<S>,
        read_clock: impl FnOnce() -> u64,
    ) -> Check<Option<Write<S>>> {
        self.deliver_after(route, key, event, 0, read_clock)
    }

    /// Deliver with an additional, local lower bound on when the previous
    /// action has ended. Applies to the next dispatch and the earliest
    /// sample behind final verification and exit. Never weakens C3 or C4.
    /// The caller supplies the bound on every delivery for the affected
    /// grant. It is not a timestamp claimed by the sender.
    pub fn deliver_after(
        &mut self,
        route: Route,
        key: Key,
        event: &Event<S>,
        occupied_until_ns: u64,
        read_clock: impl FnOnce() -> u64,
    ) -> Check<Option<Write<S>>> {
        require(route.binding_id == self.binding_id, Error::WrongBinding)?;
        self.scope.check(route.origin, event)?;
        require(
            !self.draining
                || !(matches!(event, Event::Delegate(_))
                    || self.resource.status().phase == Phase::Running
                        && matches!(event, Event::Propose(_) | Event::Commit(_))),
            Error::RetiredBinding,
        )?;
        let context = self.resource.profile().context;
        let epoch = self.resource.profile().epoch;
        // If a clock, platform or audit callback unwinds after a partial
        // change, never reuse the old binding for ordinary commands.
        let draining = core::mem::replace(&mut self.draining, true);
        let result =
            self.resource
                .receive_after(read_clock(), route.by, key, event, occupied_until_ns);
        self.draining = draining
            || context != self.resource.profile().context
            || epoch != self.resource.profile().epoch;
        result
    }

    /// Trusted local scheduling only. External inputs must pass through `deliver`.
    pub fn tick(&mut self, now: u64) -> Check {
        self.resource.tick(now)
    }

    /// Invoke the installed local skill. A proposal still needs a writer's delivery.
    pub fn step(&mut self, now: u64, key: Key, skill: &mut (impl LocalSkill<S> + ?Sized)) -> Check {
        require(
            !self.draining || self.resource.status().phase != Phase::Running,
            Error::RetiredBinding,
        )?;
        self.resource.step(now, key, skill)
    }
}
