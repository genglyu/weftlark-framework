use crate::{Audit, Check, Error, Help, Id, MAX_TIME, Platform, Profile, Resource, require};

/// A fixed-capacity set of resources sharing the same clock and scheduler.
/// Use indices returned by [`Self::register`] to avoid repeated name lookup.
/// For heterogeneous devices use `Registry::<&mut dyn Platform, N>`.
/// Each resource owns its own grant, last committed values and outstanding request.
pub struct Registry<P: Platform, const N: usize, A: Audit = ()> {
    lanes: [Option<Resource<P, A>>; N],
    used: usize,
}

impl<P: Platform, const N: usize, A: Audit> Default for Registry<P, N, A> {
    fn default() -> Self {
        const {
            assert!(N > 0);
        }
        Self {
            lanes: [const { None }; N],
            used: 0,
        }
    }
}

impl<P: Platform, const N: usize> Registry<P, N> {
    pub fn register(&mut self, profile: Profile, platform: P) -> Check<usize> {
        self.register_with_audit(profile, platform, ())
    }
}

impl<P: Platform, const N: usize, A: Audit> Registry<P, N, A> {
    pub fn register_with_audit(&mut self, profile: Profile, platform: P, audit: A) -> Check<usize> {
        require(self.used < N, Error::Capacity)?;
        for other in self.lanes.iter().flatten() {
            require(
                other.profile().resource != profile.resource,
                Error::Duplicate,
            )?;
            require(other.profile().clock == profile.clock, Error::ClockMismatch)?;
        }
        let id = self.used;
        self.lanes[id] = Some(Resource::bind_with_audit(profile, platform, audit)?);
        self.used += 1;
        Ok(id)
    }
    pub fn find(&self, resource: Id) -> Option<usize> {
        self.lanes
            .iter()
            .position(|r| r.as_ref().is_some_and(|r| r.profile().resource == resource))
    }
    pub fn lane(&mut self, id: usize) -> Option<&mut Resource<P, A>> {
        self.lanes.get_mut(id)?.as_mut()
    }

    /// Tick every resource and return up to S snapshots, earliest deadline first.
    /// No slot or permission is reserved. Deduplicate asynchronous answers externally.
    pub fn select<const S: usize>(&mut self, now: u64) -> Check<[Option<Help>; S]> {
        self.select_by(now, |a, b| a.request.until_ns < b.request.until_ns)
    }

    /// Supply a bounded strict ordering. Ties retain registration order, even if
    /// a later request displaces an entire group of equal-priority requests.
    /// Lanes with a clock regression cannot participate in this pass.
    pub fn select_by<const S: usize>(
        &mut self,
        now: u64,
        earlier: impl Fn(&Help, &Help) -> bool,
    ) -> Check<[Option<Help>; S]> {
        const {
            assert!(S > 0);
        }
        require(now <= MAX_TIME, Error::InvalidEvent)?;
        let mut slots = [None::<Help>; S];
        for lane in self.lanes.iter_mut().flatten() {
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
        Ok(slots)
    }
}
