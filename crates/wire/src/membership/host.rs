//! An extension host. Provider handles are owned by the integrating program.
use super::{Change, Directory, Map, Set};
use crate::capability::{self, Catalog, Plan, Registration, Request};
use crate::lock::{hex, manifest_id};
use crate::parse::time;
use serde_json::{Value, json};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use weftlark::{Digest, Id, MAX_TIME};

mod guarded;
pub use guarded::{BoundUse, GuardedWriter, PortUse, PreparedUse, WriteAttempt, WriterError};

/// One occurrence in the chosen plan, including read-only upstream ports.
/// The same provider can occur at multiple positions in the graph.
#[derive(Clone, Copy, Debug)]
pub struct SelectedPort<'a> {
    pub index: usize,
    pub provider: &'a str,
    pub member: &'a str,
    pub incarnation: u32,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Refusal {
    Invalid,
    Clock,
    Collision,
    /// Evidence contradicts a completed exit on a claimed resource.
    Isolated,
    Capability(capability::Failure),
    Changed,
    Connect,
    Membership(&'static str),
}

/// A passive preview. Neither a reservation nor authority to call a device.
pub struct Candidate {
    selection: Value,
    plan: Plan,
    extra: Set<String>,
    domain: Arc<()>,
    delay: u64,
    until: u64,
}

impl Candidate {
    pub fn selection(&self) -> &Value {
        &self.selection
    }
    pub fn plan(&self) -> &Plan {
        &self.plan
    }
    pub fn pin(&self) -> Digest {
        manifest_id(&self.selection)
    }
    pub fn plan_until_ns(&self) -> u64 {
        self.until
    }
}

/// Ports stay private. Check at use even if this value survived a reconnection.
/// Dropping a lease does not clear any physical resource.
pub struct Lease<T> {
    pin: String,
    job: String,
    candidate: Candidate,
    ports: T,
}
impl<T> Lease<T> {
    pub fn candidate(&self) -> &Candidate {
        &self.candidate
    }
    pub fn job(&self) -> &str {
        &self.job
    }
    pub fn pin(&self) -> &str {
        &self.pin
    }
}

/// A single serialized control plane. Use a trait object, enum, process handle,
/// or channel reference as H. Only the application defines what a port does.
pub struct Host<H> {
    domain: Arc<()>,
    directory: Directory,
    providers: Map<String, Vec<Registration<H>>>,
    owners: Map<String, String>,
    // Installation is single-use per member instance and canonical resource.
    writers: Map<String, Set<String>>,
    // A contradiction discovered after C4 can outlive the old member.
    // Keep the local veto with the canonical resource, even on rejoin.
    isolation: Map<String, Arc<AtomicBool>>,
}

impl<H> Host<H> {
    pub fn new(scope: Value) -> Result<Self, Refusal> {
        let directory = Directory::new(scope).ok_or(Refusal::Invalid)?;
        Ok(Self {
            domain: Arc::new(()),
            directory,
            providers: Map::new(),
            owners: Map::new(),
            writers: Map::new(),
            isolation: Map::new(),
        })
    }

    pub fn scope_id(&self) -> &str {
        &self.directory.id
    }
    pub fn owner_of(&self, claim: &str) -> Option<&str> {
        self.directory.held.get(claim).map(String::as_str)
    }
    /// An additional local veto independent of the directory's claim owner.
    /// Persist this incident and reconcile it with the physical resource
    /// owner before constructing a replacement domain.
    pub fn isolated(&self, resource: &str) -> bool {
        self.isolation
            .get(resource)
            .is_some_and(|v| v.load(Ordering::Acquire))
    }

    /// Import a resource owner's independent veto, including at startup or
    /// after the original attempt was dropped. Only the trusted management
    /// plane may call this. Keep the original evidence and incident externally.
    /// Returns true on the first change. This neither actuates a stop nor
    /// releases a claim. The platform must also protect in-flight work.
    pub fn isolate(&mut self, resource: &str) -> Result<bool, Refusal> {
        if !Id::is_token(resource) {
            return Err(Refusal::Invalid);
        }
        let veto = self.isolation.entry(resource.to_owned()).or_default();
        Ok(!veto.swap(true, Ordering::AcqRel))
    }

    pub fn now(&self) -> u64 {
        self.directory.now
    }

    /// Earliest membership or task expiry, including draining members.
    /// Other guards and the platform can require an earlier wake-up.
    pub fn next_deadline(&self) -> Option<u64> {
        let d = &self.directory;
        [d.members_due.first(), d.jobs_due.first()]
            .into_iter()
            .flatten()
            .map(|(t, _)| *t)
            .min()
    }

    fn update(&mut self, event: &Value) -> Result<Change, Refusal> {
        let change = self.directory.step(event).ok_or(Refusal::Invalid)?;
        for name in &change.departed {
            self.writers.remove(name);
            if let Some(ports) = self.providers.remove(name) {
                for p in ports {
                    self.owners.remove(&p.name);
                }
            }
        }
        Ok(change)
    }

    /// Post-authentication domain events. Use join and bind for installation.
    /// A rejected operation can also report expirations. Process all of them.
    pub fn control(&mut self, event: &Value) -> Result<Change, Refusal> {
        if matches!(event["op"].as_str(), Some("join" | "bind")) {
            return Err(Refusal::Invalid);
        }
        self.update(event)
    }

    /// Advance even on silence. Apply returned retirements before continuing.
    pub fn tick(&mut self, now: u64) -> Result<Change, Refusal> {
        self.update(&json!({"op":"tick","at_ns":now.to_string(),"scope":self.scope_id()}))
    }

    /// Register a complete local bundle after polling the host clock. No code
    /// is loaded from an offer. The same provider name cannot shadow a peer.
    pub fn join(
        &mut self,
        name: &str,
        incarnation: u32,
        until: u64,
        ports: Vec<Registration<H>>,
    ) -> Result<Change, Refusal> {
        if ports.is_empty() {
            return Err(Refusal::Invalid);
        }
        let mut offers = Map::new();
        for port in &ports {
            if !Id::is_token(&port.name) || !capability::valid_offer(&port.offer) {
                return Err(Refusal::Invalid);
            }
            if self
                .owners
                .get(&port.name)
                .is_some_and(|owner| owner != name)
                || offers.insert(&port.name, &port.offer).is_some()
            {
                return Err(Refusal::Collision);
            }
        }
        let manifest = hex(&manifest_id(&json!({"offers":offers})));
        let change=self.update(&json!({"op":"join","scope":self.scope_id(),"at_ns":self.now().to_string(),
            "member":name,"incarnation":incarnation,"until_ns":until.to_string(),"manifest":manifest}))?;
        if change.code == "ok" {
            for p in &ports {
                self.owners.insert(p.name.clone(), name.to_owned());
            }
            self.providers.insert(name.to_owned(), ports);
        }
        Ok(change)
    }

    /// Resolve only eligible members. Include all task-specific shared claims
    /// in extra. The host also reserves every selected port's exclusive claims.
    /// Archive the second return value outside the live working set.
    pub fn preview(
        &self,
        job: &str,
        until: u64,
        extra: Set<String>,
        mut request: Request,
        mut review: impl FnMut(&str, &Value, &H) -> Option<Value>,
    ) -> Result<(Candidate, Value), Refusal> {
        let d = &self.directory;
        if request.at_ns != d.now {
            return Err(Refusal::Clock);
        }
        if !Id::is_token(job)
            || until > MAX_TIME
            || until <= d.now
            || !extra.iter().all(|x| Id::is_token(x))
            || request.scope["world"] != d.scope["world"]
            || request.scope["clock"] != d.scope["clock"]
        {
            return Err(Refusal::Invalid);
        }
        if d.used.contains(job) {
            return Err(Refusal::Membership("reused"));
        }
        request.busy.extend(d.held.keys().cloned());
        request.busy.extend(
            self.isolation
                .iter()
                .filter(|(_, loss)| loss.load(Ordering::Acquire))
                .map(|(resource, _)| resource.clone()),
        );
        if !extra.is_disjoint(&request.busy) {
            return Err(Refusal::Membership("busy"));
        }
        let endpoints = self
            .providers
            .iter()
            .filter(|(id, _)| !d.online[*id].draining)
            .flat_map(|(_, group)| group.iter())
            .map(|p| Registration {
                name: p.name.clone(),
                offer: p.offer.clone(),
                handle: &p.handle,
            });
        let catalog = Catalog::discover(request, endpoints, |id, o, h| review(id, o, h))
            .map_err(Refusal::Capability)?;
        let plan = catalog.resolve().map_err(Refusal::Capability)?;
        let packet = catalog.packet();
        let mut members = Map::new();
        let mut claims = extra.clone();
        let mut horizon = until;
        for step in plan.record()["steps"].as_array().unwrap() {
            let provider = step["provider"].as_str().unwrap();
            let name = &self.owners[provider];
            let m = &d.online[name];
            horizon = horizon.min(m.until);
            members.insert(
                name,
                json!({"manifest":m.manifest,"incarnation":m.incarnation}),
            );
            for key in packet["offers"][provider]["resources"].as_array().unwrap() {
                claims.insert(key.as_str().unwrap().to_owned());
            }
        }
        let delay = time(&plan.record()["delay_ns"]).unwrap();
        let plan_until = time(&plan.record()["until_ns"]).unwrap();
        if d.now + delay >= horizon {
            return Err(Refusal::Membership("expired"));
        }
        let selection = json!({"scope":d.id,"job":job,"until_ns":until.min(plan_until).to_string(),
            "plan":hex(&plan.id()),"members":members,"claims":claims});
        Ok((
            Candidate {
                selection,
                plan,
                extra,
                domain: self.domain.clone(),
                delay,
                until: plan_until,
            },
            catalog.into_packet(),
        ))
    }

    /// Refresh the entire catalog under the owner's exclusive borrow, confirm
    /// the exact instance set, assemble passive handles and reserve atomically.
    /// No actuation or I/O inside connect. Production hosts account for this
    /// work in their timing model and recheck at the physical writer.
    /// The new snapshot is returned for archiving, never held by the lease.
    pub fn bind<T>(
        &mut self,
        expected: &Candidate,
        request: Request,
        review: impl FnMut(&str, &Value, &H) -> Option<Value>,
        mut connect: impl FnMut(&str, &H, Map<&str, T>) -> Option<T>,
    ) -> Result<(Lease<T>, Value), Refusal> {
        if !Arc::ptr_eq(&self.domain, &expected.domain) {
            return Err(Refusal::Changed);
        }
        let job = expected.selection["job"].as_str().unwrap();
        let (candidate, snapshot) = self.preview(
            job,
            time(&expected.selection["until_ns"]).unwrap(),
            expected.extra.clone(),
            request,
            review,
        )?;
        if expected.selection != candidate.selection {
            return Err(Refusal::Changed);
        }
        let ports = candidate.plan.assemble(|id, inputs| {
            let member = &self.owners[id];
            let port = self.providers[member]
                .iter()
                .find(|p| p.name == id)
                .ok_or(Refusal::Changed)?;
            connect(id, &port.handle, inputs).ok_or(Refusal::Connect)
        })?;
        let result = self.update(
            &json!({"op":"bind","scope":self.scope_id(),"at_ns":self.now().to_string(),
                    "selection":candidate.selection}),
        )?;
        if result.code != "ok" {
            return Err(Refusal::Membership(result.code));
        }
        Ok((
            Lease {
                pin: hex(&candidate.pin()),
                job: job.to_owned(),
                candidate,
                ports,
            },
            snapshot,
        ))
    }

    /// Inspect the exact held path at the most recently polled execution time.
    /// The callback receives the exclusive membership horizon. At the final
    /// point also check device health, grant, revocation and use deadlines.
    /// A successful lookup can precede notification of a real loss. Within
    /// the callback, independently interlock the entire selected route,
    /// including live upstream inputs shared by otherwise local adapters.
    /// If continuity is unproved, withhold ordinary use even on Ok.
    /// Never retain a returned raw handle for use outside this check.
    pub fn access<T, R>(
        &self,
        lease: &mut Lease<T>,
        now: u64,
        invoke: impl FnOnce(&mut T, u64) -> R,
    ) -> Result<R, Refusal> {
        let until = self.horizon(lease, now)?;
        Ok(invoke(&mut lease.ports, until))
    }

    fn selected_offer<'a>(
        &'a self,
        selection: &Value,
        index: usize,
        provider: &str,
    ) -> Result<(SelectedPort<'a>, &'a Value), Refusal> {
        let member = self.owners.get(provider).ok_or(Refusal::Changed)?;
        let incarnation = selection["members"][member]["incarnation"]
            .as_u64()
            .ok_or(Refusal::Changed)? as u32;
        let registration = self
            .providers
            .get(member)
            .and_then(|items| items.iter().find(|p| p.name == provider))
            .ok_or(Refusal::Changed)?;
        Ok((
            SelectedPort {
                index,
                provider: &registration.name,
                member,
                incarnation,
            },
            &registration.offer,
        ))
    }

    /// Fold the current selection from the leaves to the root (index zero).
    /// Each occurrence has its own step and named inputs, including shared
    /// providers reached via different slots. No handles or I/O are exposed.
    /// Use a side-effect-free inspector: a later branch can reject the fold.
    /// This checks the lease at `now`, not the health of the physical path.
    pub fn inspect_selection<'a, T, R>(
        &'a self,
        lease: &Lease<T>,
        now: u64,
        mut inspect: impl FnMut(SelectedPort<'a>, &'a Value, Map<&str, R>) -> Result<R, Refusal>,
    ) -> Result<R, Refusal> {
        self.horizon(lease, now)?;
        let candidate = lease.candidate();
        candidate.plan().assemble_indexed(|index, id, children| {
            let (port, offer) = self.selected_offer(candidate.selection(), index, id)?;
            inspect(port, offer, children)
        })
    }

    fn horizon<T>(&self, lease: &Lease<T>, now: u64) -> Result<u64, Refusal> {
        let d = &self.directory;
        if now != d.now {
            return Err(Refusal::Clock);
        }
        let j = d
            .jobs
            .get(&lease.job)
            .filter(|j| j.pin == lease.pin && Arc::ptr_eq(&self.domain, &lease.candidate.domain))
            .ok_or(Refusal::Membership("unrelated"))?;
        if j.retired.is_some() {
            return Err(Refusal::Membership("retiring"));
        }
        if j.claims.iter().any(|claim| self.isolated(claim)) {
            return Err(Refusal::Isolated);
        }
        let until = d.horizon(j).min(lease.candidate.until);
        if now + lease.candidate.delay >= until {
            return Err(Refusal::Membership("expired"));
        }
        Ok(until)
    }
}
