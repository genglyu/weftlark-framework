use crate::{
    Audit, Check, Error, Help, Id, Inline, MAX_TIME, Platform, Profile, Resource, Storage, require,
};

/// Share a clock between N preallocated lanes. N and S are local deployment
/// choices. Heterogeneous platforms can implement `&mut dyn Platform<S>`.
pub struct Registry<P: Platform<S>, const N: usize, A: Audit<S> = (), S: Storage = Inline> {
    lanes: [Option<Resource<P, A, S>>; N],
    used: usize,
}

impl<S: Storage, P: Platform<S>, const N: usize, A: Audit<S>> Default for Registry<P, N, A, S> {
    fn default() -> Self {
        Self {
            lanes: [const { None }; N],
            used: 0,
        }
    }
}

impl<S: Storage, P: Platform<S>, const N: usize> Registry<P, N, (), S> {
    pub fn register(&mut self, profile: Profile<S>, platform: P) -> Check<usize> {
        self.register_with_audit(profile, platform, ())
    }
}

impl<S: Storage, P: Platform<S>, const N: usize, A: Audit<S>> Registry<P, N, A, S> {
    pub fn register_with_audit(
        &mut self,
        profile: Profile<S>,
        platform: P,
        audit: A,
    ) -> Check<usize> {
        require(self.used < N, Error::Capacity)?;
        require(self.find(profile.resource).is_none(), Error::Duplicate)?;
        if let Some(first) = self.lanes[0].as_ref() {
            require(first.profile().clock == profile.clock, Error::ClockMismatch)?;
        }
        let id = self.used;
        self.lanes[id] = Some(Resource::bind_with_audit(profile, platform, audit)?);
        self.used += 1;
        Ok(id)
    }
    pub fn find(&self, resource: Id) -> Option<usize> {
        self.lanes[..self.used]
            .iter()
            .position(|r| r.as_ref().is_some_and(|r| r.profile().resource == resource))
    }
    pub fn lane(&mut self, id: usize) -> Option<&mut Resource<P, A, S>> {
        self.lanes.get_mut(id)?.as_mut()
    }

    /// Tick every resource and return up to K snapshots, earliest deadline first.
    /// No slot or permission is reserved. Deduplicate asynchronous answers externally.
    pub fn select<const K: usize>(&mut self, now: u64) -> Check<[Option<Help>; K]> {
        self.select_by(now, earliest_deadline)
    }

    /// Supply a strict ordering. Ties retain registration order.
    pub fn select_by<const K: usize>(
        &mut self,
        now: u64,
        earlier: impl Fn(&Help, &Help) -> bool,
    ) -> Check<[Option<Help>; K]> {
        let mut slots = [None; K];
        self.select_into(now, &mut slots, earlier)?;
        Ok(slots)
    }
    /// A zero-length budget still advances all watchdogs.
    pub fn select_into(
        &mut self,
        now: u64,
        slots: &mut [Option<Help>],
        earlier: impl Fn(&Help, &Help) -> bool,
    ) -> Check {
        select_from(
            self.lanes[..self.used].iter_mut().flatten(),
            now,
            slots,
            earlier,
        )
    }
}

/// Default attention order. For equal deadlines keep registration order.
pub fn earliest_deadline(a: &Help, b: &Help) -> bool {
    a.request.until_ns < b.request.until_ns
}

/// No allocation or reordering of lanes. A clock regression disqualifies a
/// lane for this pass, including when the budget is zero.
fn select_from<'a, S: Storage + 'a, P: Platform<S> + 'a, A: Audit<S> + 'a>(
    lanes: impl Iterator<Item = &'a mut Resource<P, A, S>>,
    now: u64,
    slots: &mut [Option<Help>],
    earlier: impl Fn(&Help, &Help) -> bool,
) -> Check {
    slots.fill(None);
    require(now <= MAX_TIME, Error::InvalidEvent)?;
    for lane in lanes {
        if lane.tick(now).is_err() {
            continue;
        }
        let Some(item) = lane.help() else { continue };
        if let Some(pos) = slots
            .iter()
            .position(|slot| slot.as_ref().is_none_or(|other| earlier(&item, other)))
        {
            slots[pos..].rotate_right(1);
            slots[pos] = Some(item);
        }
    }
    Ok(())
}

#[cfg(feature = "alloc")]
mod dynamic {
    use super::*;
    use alloc::{collections::BTreeMap, vec::Vec};

    /// Build during admission. Indices are stable for the lifetime of the
    /// registry. Use one symbol table per registry when interning long IDs.
    pub struct DynamicRegistry<P: Platform<S>, A: Audit<S> = (), S: Storage = crate::Dynamic> {
        lanes: Vec<Resource<P, A, S>>,
        index: BTreeMap<Id, usize>,
    }
    impl<S: Storage, P: Platform<S>, A: Audit<S>> Default for DynamicRegistry<P, A, S> {
        fn default() -> Self {
            Self {
                lanes: Vec::new(),
                index: BTreeMap::new(),
            }
        }
    }
    impl<S: Storage, P: Platform<S>> DynamicRegistry<P, (), S> {
        pub fn register(&mut self, profile: Profile<S>, platform: P) -> Check<usize> {
            self.register_with_audit(profile, platform, ())
        }
    }
    impl<S: Storage, P: Platform<S>, A: Audit<S>> DynamicRegistry<P, A, S> {
        pub fn register_with_audit(
            &mut self,
            profile: Profile<S>,
            platform: P,
            audit: A,
        ) -> Check<usize> {
            let name = profile.resource;
            require(!self.index.contains_key(&name), Error::Duplicate)?;
            if let Some(first) = self.lanes.first() {
                require(first.profile().clock == profile.clock, Error::ClockMismatch)?;
            }
            let id = self.lanes.len();
            self.lanes.try_reserve(1).map_err(|_| Error::Capacity)?;
            self.lanes
                .push(Resource::bind_with_audit(profile, platform, audit)?);
            self.index.insert(name, id);
            Ok(id)
        }
        pub fn find(&self, resource: Id) -> Option<usize> {
            self.index.get(&resource).copied()
        }
        pub fn lane(&mut self, id: usize) -> Option<&mut Resource<P, A, S>> {
            self.lanes.get_mut(id)
        }
        /// Same watchdogs and stable ordering as [`Registry::select_into`].
        pub fn select_into(
            &mut self,
            now: u64,
            slots: &mut [Option<Help>],
            earlier: impl Fn(&Help, &Help) -> bool,
        ) -> Check {
            select_from(self.lanes.iter_mut(), now, slots, earlier)
        }
    }
}
#[cfg(feature = "alloc")]
pub use dynamic::DynamicRegistry;
