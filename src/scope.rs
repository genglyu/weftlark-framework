use crate::{Check, Error, Event, Id, Role, require};

pub const SCOPE_VERSION: &str = "1";

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum World {
    Simulation,
    Physical,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Source {
    Local,
    Measurement,
    Receipt,
    Forecast,
    Assessment,
    Truth,
    Replay,
}

/// Use an authenticated channel to supply this value in a live adapter.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Origin {
    pub world: World,
    pub run: Id,
    pub source: Source,
}

/// Immutable receiver binding for one run. Source checks never advance time.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Scope {
    world: World,
    run: Id,
}

impl Scope {
    pub fn new(world: World, run: Id) -> Check<Self> {
        require(run.valid(), Error::InvalidScope)?;
        Ok(Self { world, run })
    }

    pub fn world(&self) -> World {
        self.world
    }
    pub fn run(&self) -> Id {
        self.run
    }

    /// Check this before parsing the inner event, following Scope 1 error order.
    pub fn validate(&self, origin: Origin) -> Check {
        require(origin.run.valid(), Error::InvalidScope)?;
        require(origin.world == self.world, Error::WrongWorld)?;
        require(origin.run == self.run, Error::WrongRun)
    }

    /// Use this for the configuration record, which is outside the resource clock.
    pub fn check_configure(&self, origin: Origin) -> Check {
        self.validate(origin)?;
        require(origin.source == Source::Local, Error::WrongSource)
    }

    /// Check the operation itself, independently of the claimed sender role.
    pub fn check<S: crate::Storage>(&self, origin: Origin, event: &Event<S>) -> Check {
        self.validate(origin)?;
        let source = match event.role() {
            Role::Observer => Source::Measurement,
            Role::Device => Source::Receipt,
            Role::Verifier => Source::Assessment,
            Role::Advisor => Source::Forecast,
            Role::Issuer | Role::Platform | Role::Provider | Role::Writer => Source::Local,
        };
        require(origin.source == source, Error::WrongSource)
    }
}
