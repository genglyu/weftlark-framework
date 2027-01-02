//! Bounded, non-real-time workers for one validity domain.
//!
//! Create separate pools for independent questions or budgets. Jobs get a
//! cancellation flag, never a writer. The caller must isolate worker code,
//! pass immutable inputs, and recheck any returned value at its point of use.
//! These channels and threads are unsuitable for a hard real-time callback.
use std::io;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, SyncSender};
use std::thread;

use weftlark::{Digest, Id, MAX_TIME, World};

/// Identity of the consumer's snapshot. Include clock continuity, selected
/// dependencies, interpretation and question in the binding. Never reuse a
/// generation after a change, even on rollback to the same configuration.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Basis {
    pub world: World,
    pub run: Id,
    pub binding: Digest,
    pub generation: u64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Kind {
    /// May only inform a suggestion. Keep the producer simulation separate.
    Forecast,
    /// Raw input for validation. Preserve the original capture in the payload.
    Sensor,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Job {
    pub basis: Basis,
    pub kind: Kind,
    pub branch: Id,
    /// Exclusive deadline in the receiver's clock, independent of sensor TTL.
    pub until_ns: u64,
}

/// In-process identity, distinct even for identical jobs in different pools.
#[derive(Clone, Debug)]
pub struct Ticket(Arc<AtomicBool>);

impl PartialEq for Ticket {
    fn eq(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.0, &other.0)
    }
}
impl Eq for Ticket {}

pub struct Cancel(Arc<AtomicBool>);
impl Cancel {
    /// Cooperative cancellation. A running task may still hold resources.
    pub fn cancelled(&self) -> bool {
        self.0.load(Ordering::Acquire)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum SubmitError {
    Invalid,
    Full,
    Closed,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Rejected {
    Cancelled,
    Panicked,
    Clock,
    Expired,
    Obsolete,
}

#[derive(Debug)]
pub struct Completion<T> {
    pub ticket: Ticket,
    pub job: Job,
    pub result: Result<T, Rejected>,
}

struct Work<T> {
    execute: Box<dyn FnOnce(Cancel) -> T + Send>,
    ticket: Ticket,
}

struct Pending {
    start: u64,
    ticket: Ticket,
    job: Job,
    clock_lost: bool,
}

struct Lane<T> {
    send: Option<SyncSender<Work<T>>>,
    pending: Option<Pending>,
}

/// Each worker holds one job until its result is collected. There is no
/// backlog behind a busy worker. Completion order confers no priority.
pub struct Pool<T> {
    lanes: Vec<Lane<T>>,
    done: Receiver<(usize, Result<T, Rejected>)>,
    last_ns: u64,
    closed: bool,
}

impl<T: Send + 'static> Pool<T> {
    /// Allocate and start threads outside any control callback.
    pub fn new(capacity: usize) -> io::Result<Self> {
        if capacity == 0 {
            return Err(io::Error::from(io::ErrorKind::InvalidInput));
        }
        let (reply, done) = mpsc::sync_channel(capacity);
        let mut lanes = Vec::with_capacity(capacity);
        for index in 0..capacity {
            let (send, receive) = mpsc::sync_channel::<Work<T>>(1);
            let reply = reply.clone();
            thread::Builder::new()
                .name(format!("weftlark-{index}"))
                .spawn(move || {
                    while let Ok(work) = receive.recv() {
                        let cancel = Cancel(work.ticket.0);
                        let result = if cancel.cancelled() {
                            drop(work.execute);
                            Err(Rejected::Cancelled)
                        } else {
                            catch_unwind(AssertUnwindSafe(|| (work.execute)(cancel)))
                                .map_err(|_| Rejected::Panicked)
                        };
                        if reply.send((index, result)).is_err() {
                            break;
                        }
                    }
                })?;
            lanes.push(Lane {
                send: Some(send),
                pending: None,
            });
        }
        Ok(Self {
            lanes,
            done,
            last_ns: 0,
            closed: false,
        })
    }

    fn advance(&mut self, now_ns: u64) -> bool {
        if now_ns < self.last_ns || now_ns > MAX_TIME {
            for entry in self.lanes.iter_mut().filter_map(|l| l.pending.as_mut()) {
                entry.clock_lost = true;
            }
            return false;
        }
        self.last_ns = now_ns;
        true
    }

    /// Refuse overload immediately. Never wait for an earlier branch to finish.
    pub fn submit(
        &mut self,
        now_ns: u64,
        job: Job,
        execute: impl FnOnce(Cancel) -> T + Send + 'static,
    ) -> Result<Ticket, SubmitError> {
        if self.closed {
            return Err(SubmitError::Closed);
        }
        if !self.advance(now_ns)
            || job.until_ns <= now_ns
            || job.until_ns > MAX_TIME
            || !job.branch.valid()
            || !job.basis.run.valid()
            || job.basis.generation == 0
        {
            return Err(SubmitError::Invalid);
        }
        let lane = self
            .lanes
            .iter_mut()
            .find(|l| l.pending.is_none())
            .ok_or(SubmitError::Full)?;
        let ticket = Ticket(Arc::new(AtomicBool::new(false)));
        let work = Work {
            execute: Box::new(execute),
            ticket: ticket.clone(),
        };
        lane.send
            .as_ref()
            .ok_or(SubmitError::Closed)?
            .try_send(work)
            .map_err(|_| SubmitError::Closed)?;
        lane.pending = Some(Pending {
            start: now_ns,
            ticket: ticket.clone(),
            job,
            clock_lost: false,
        });
        Ok(ticket)
    }

    /// Collect at most one reply without waiting. Supply the actual receiver
    /// time on every call. A rollback invalidates *all* pending work even if
    /// the old reading is later reached again.
    pub fn try_take(&mut self, now_ns: u64, current: Basis) -> Option<Completion<T>> {
        self.advance(now_ns);
        let (index, raw) = self.done.try_recv().ok()?;
        let pending = self.lanes[index].pending.take().expect("one job per slot");
        let Pending {
            start,
            ticket,
            job,
            clock_lost,
        } = pending;
        let result = if ticket.0.load(Ordering::Acquire) {
            Err(Rejected::Cancelled)
        } else if raw.is_err() {
            raw
        } else if clock_lost || now_ns < start {
            Err(Rejected::Clock)
        } else if now_ns >= job.until_ns {
            Err(Rejected::Expired)
        } else if current != job.basis {
            Err(Rejected::Obsolete)
        } else {
            raw
        };
        Some(Completion {
            ticket,
            job,
            result,
        })
    }
}

impl<T> Pool<T> {
    pub fn outstanding(&self) -> usize {
        self.lanes.iter().filter(|l| l.pending.is_some()).count()
    }

    /// Cancellation is terminal for use, even when the value is already queued.
    pub fn cancel(&mut self, ticket: &Ticket) -> bool {
        self.lanes
            .iter()
            .filter_map(|l| l.pending.as_ref())
            .any(|p| &p.ticket == ticket && !p.ticket.0.swap(true, Ordering::AcqRel))
    }

    /// Stop admission and request cancellation. Continue polling to account
    /// for actual completions. Neither this call nor Drop joins a worker or
    /// proves that any external device has drained.
    pub fn close(&mut self) {
        self.closed = true;
        for lane in &mut self.lanes {
            if let Some(p) = &lane.pending {
                p.ticket.0.store(true, Ordering::Release);
            }
            lane.send = None;
        }
    }
}

impl<T> Drop for Pool<T> {
    fn drop(&mut self) {
        self.close();
    }
}
