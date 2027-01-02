//! Sensor View 1. A host installs a receiver contract before a synchronous trial.
//! Only the trusted instrument adapter may assign a measurement origin.
//! Project again for narrower recipients. This cannot detect fabricated readings.

use crate::{Id, MAX_TIME};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Binding {
    pub run: Id,
    pub view: Id,
    pub epoch: Id,
    pub clock: Id,
}

#[derive(Clone, Copy, Debug)]
pub struct Channel {
    pub name: Id,
    pub min: i32,
    pub max: i32,
    pub required: bool,
}

#[derive(Clone, Copy, Debug)]
pub struct Plan<'a> {
    pub binding: Binding,
    pub period_ns: u64,
    pub ttl_ns: u64,
    pub channels: &'a [Channel],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Origin {
    Measurement,
    Prediction,
    Private,
}

#[derive(Clone, Copy, Debug)]
pub struct Reading {
    pub name: Id,
    pub value: Option<i32>,
}

#[derive(Debug)]
pub struct Frame<'a> {
    pub binding: Binding,
    pub origin: Origin,
    pub seq: u32,
    pub sampled_ns: u64,
    pub values: &'a [Reading],
}

#[derive(Debug, PartialEq, Eq)]
pub enum Rejection {
    InvalidView,
    InvalidFrame,
    Closed,
}

/// The only payload to forward over the already bound channel.
#[derive(Debug)]
pub struct Sample<'a> {
    pub seq: u32,
    pub sampled_ns: u64,
    readings: &'a [Reading],
}

impl Sample<'_> {
    pub fn values(&self) -> impl ExactSizeIterator<Item = Option<i32>> + '_ {
        self.readings.iter().map(|reading| reading.value)
    }
}

/// One stream per receiver, including on replay. Discard on transport failure.
pub struct View<'a> {
    plan: Plan<'a>,
    last_ns: u64,
    seq: u32,
    closed: bool,
}

impl<'a> View<'a> {
    pub fn open(plan: Plan<'a>) -> Result<Self, Rejection> {
        let Binding {
            run,
            view,
            epoch,
            clock,
        } = plan.binding;
        if ![run, view, epoch, clock].iter().all(Id::valid)
            || !(1..=MAX_TIME).contains(&plan.period_ns)
            || !(1..=MAX_TIME).contains(&plan.ttl_ns)
            || plan.channels.is_empty()
            || plan.channels.iter().enumerate().any(|(i, c)| {
                !c.name.valid()
                    || c.min > c.max
                    || plan.channels[..i].iter().any(|prev| prev.name == c.name)
            })
        {
            return Err(Rejection::InvalidView);
        }
        Ok(Self {
            plan,
            last_ns: 0,
            seq: 0,
            closed: false,
        })
    }

    /// Supply the receiver's own clock at release. Reject the entire frame
    /// before exposing any value. A rejected stream cannot be resumed.
    pub fn accept<'b>(&mut self, now_ns: u64, frame: Frame<'b>) -> Result<Sample<'b>, Rejection> {
        if self.closed {
            return Err(Rejection::Closed);
        }
        let plan = self.plan;
        if plan.binding != frame.binding
            || frame.origin != Origin::Measurement
            || self.seq.checked_add(1) != Some(frame.seq)
            || u64::from(self.seq).checked_mul(plan.period_ns) != Some(frame.sampled_ns)
            || !(self.last_ns..=MAX_TIME).contains(&now_ns)
            || now_ns < frame.sampled_ns
            || now_ns - frame.sampled_ns >= plan.ttl_ns
            || frame.values.len() != plan.channels.len()
            || plan.channels.iter().zip(frame.values).any(|(c, r)| {
                c.name != r.name
                    || match r.value {
                        None => c.required,
                        Some(n) => !(c.min..=c.max).contains(&n),
                    }
            })
        {
            self.closed = true;
            return Err(Rejection::InvalidFrame);
        }
        self.last_ns = now_ns;
        self.seq = frame.seq;
        Ok(Sample {
            seq: frame.seq,
            sampled_ns: frame.sampled_ns,
            readings: frame.values,
        })
    }
}
