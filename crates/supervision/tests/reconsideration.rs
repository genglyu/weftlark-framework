use weftlark::{Id, MAX_TIME};
use weftlark_supervision::reconsideration::*;

fn plan() -> Plan {
    let id = |s| Id::new(s).unwrap();
    Plan {
        scope: Scope {
            receiver: id("cart"),
            question: id("localize"),
            method: id("side"),
            context: id("fixture"),
            epoch: id("r3"),
        },
        max_deferrals: 2,
        ttl_ns: 5,
    }
}

fn offer(seq: u64, guard: Guard) -> Event {
    Event::Offer { seq, guard }
}
fn flat(seq: u64, sampled_ns: u64) -> Event {
    Event::Local {
        seq,
        sampled_ns,
        effect: Effect::Flat,
    }
}

#[test]
fn transfers_cannot_buy_deferrals_or_move_the_deadline() {
    let mut r = Review::new(plan()).unwrap();
    let mut next = |now, event| r.apply(Some(plan().scope), now, event);
    assert_eq!(next(0, Event::Peer), Reply::Hint);
    assert_eq!(next(1, offer(1, Guard::Optional)), Reply::Recheck);
    assert_eq!(next(4, flat(1, 1)), Reply::Recorded);
    for _ in 0..1000 {
        assert_eq!(next(5, Event::Peer), Reply::Hint);
    }
    assert_eq!(next(5, offer(2, Guard::Optional)), Reply::Defer);
    assert_eq!(next(6, offer(3, Guard::Optional)), Reply::Recheck);
    assert_eq!(next(6, flat(3, 6)), Reply::Recorded);
    assert_eq!(next(6, offer(4, Guard::Unfunded)), Reply::Budget);
    assert_eq!(next(6, offer(5, Guard::Optional)), Reply::Defer);
    assert_eq!(next(6, Event::Peer), Reply::Hint);
    assert_eq!(next(6, offer(6, Guard::Optional)), Reply::Defer);
    assert_eq!(next(6, offer(7, Guard::Optional)), Reply::Recheck);
}

#[test]
fn protect_the_remaining_option_and_require_a_new_attempt() {
    let mut r = Review::new(plan()).unwrap();
    let mut next = |event| r.apply(Some(plan().scope), 1, event);
    assert_eq!(next(offer(1, Guard::Protected)), Reply::Recheck);
    assert_eq!(next(flat(1, 1)), Reply::Recorded);
    assert_eq!(next(offer(2, Guard::Protected)), Reply::Recheck);
    assert_eq!(next(offer(3, Guard::Optional)), Reply::Recheck);
    assert_eq!(next(flat(2, 1)), Reply::Invalid);
    assert_eq!(next(flat(3, 1)), Reply::Obsolete);
}

#[test]
fn no_revival_after_replacement_or_lost_monitor() {
    let scope = plan().scope;
    let mut replacement = scope;
    replacement.epoch = Id::new("r4").unwrap();
    for current in [None, Some(replacement)] {
        let mut r = Review::new(plan()).unwrap();
        assert_eq!(
            r.apply(Some(scope), 0, offer(1, Guard::Optional)),
            Reply::Recheck
        );
        assert_eq!(r.apply(Some(scope), 1, flat(1, 0)), Reply::Recorded);
        assert_eq!(r.apply(current, 1, Event::Peer), Reply::Obsolete);
        assert_eq!(
            r.apply(Some(scope), 2, offer(2, Guard::Optional)),
            Reply::Obsolete
        );
    }
}

#[test]
fn counts_and_times_are_bounded() {
    let mut p = plan();
    p.max_deferrals = MAX_TIME + 1;
    assert_eq!(Review::new(p).unwrap_err(), Reply::Invalid);
    p.max_deferrals = 0;
    let mut r = Review::new(p).unwrap();
    assert_eq!(
        r.apply(Some(p.scope), MAX_TIME + 1, Event::Peer),
        Reply::Invalid
    );
    p.ttl_ns = 0;
    assert_eq!(Review::new(p).unwrap_err(), Reply::Invalid);
}
