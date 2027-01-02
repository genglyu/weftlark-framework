use weftlark::{Grade, Id, Key, MAX_TIME, Stamp};

/// Bind a domain measurement to the question asked by this verifier.
/// Use the accepted effect's proof and stamp, and the independently selected
/// run, key, goal, criterion, object, quantity and unit.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Claim {
    pub run: Id,
    pub key: Key,
    pub goal: Id,
    pub criterion: Id,
    pub subject: Id,
    pub quantity: Id,
    pub unit: Id,
    pub proof: u32,
    pub stamp: Stamp,
}

/// Raw identities within the same trusted namespace. Include all roots
/// relevant to the specified failure (including calibration, derived inputs
/// and shared references). None means the inventory is incomplete. Only use
/// Some(&[]) when the sensor and calibration cover all relevant roots.
#[derive(Debug, Clone, Copy)]
pub struct Sources<'a> {
    pub sensor: Id,
    pub calibration: Id,
    pub other_roots: Option<&'a [Id]>,
}

/// The caller opens the original record and retains the derivation behind
/// 'capture'. A fresh name on a forwarded sample cannot change its roots.
#[derive(Debug)]
pub struct Reading<'a, T> {
    pub claim: Claim,
    pub capture: Id,
    pub sources: Sources<'a>,
    pub value: T,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Gap {
    WrongClaim,
    Incomplete,
    Shared(Id),
}

impl Sources<'_> {
    fn roots(&self) -> Result<impl Iterator<Item = Id> + '_, Gap> {
        let extra = self.other_roots.ok_or(Gap::Incomplete)?;
        if !self.sensor.valid() || !self.calibration.valid() || !extra.iter().all(Id::valid) {
            return Err(Gap::Incomplete);
        }
        Ok([self.sensor, self.calibration]
            .into_iter()
            .chain(extra.iter().copied()))
    }
}

impl Claim {
    pub(crate) fn valid(&self) -> bool {
        let s = self.stamp;
        self.key.generation > 0
            && self.proof > 0
            && [
                self.run,
                self.key.resource,
                self.key.task,
                self.goal,
                self.criterion,
                self.subject,
                self.quantity,
                self.unit,
                s.clock,
                s.context,
            ]
            .iter()
            .all(Id::valid)
            && s.sampled_ns >= s.error_ns
            && s.sampled_ns
                .checked_add(s.error_ns)
                .is_some_and(|t| t <= MAX_TIME)
    }

    /// Run the domain grader only with an applicable measurement whose declared
    /// dependencies are disjoint from the controller's. Map gaps to Unknown
    /// for this item and preserve separately established failures and holds.
    ///
    /// This is a conservative filter. It cannot authenticate sources, discover
    /// undisclosed dependencies, establish freshness or certify physical exit.
    /// Compare large inventories outside the control loop.
    pub fn grade<T>(
        &self,
        control: Sources<'_>,
        reading: &Reading<'_, T>,
        evaluate: impl FnOnce(&T) -> Grade,
    ) -> Result<Grade, Gap> {
        if self != &reading.claim || !self.valid() {
            return Err(Gap::WrongClaim);
        }
        if !reading.capture.valid() {
            return Err(Gap::Incomplete);
        }
        for root in control.roots()? {
            if reading.sources.roots()?.any(|candidate| candidate == root) {
                return Err(Gap::Shared(root));
            }
        }
        Ok(evaluate(&reading.value))
    }
}
