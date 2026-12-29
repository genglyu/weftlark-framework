use weftlark::{
    Grade, MAX_TIME,
    sampling::{Error, Frame, Reason, Status, Window},
};

const W: Window = Window {
    opened_ns: 360,
    decide_by_ns: 370,
    effect_by_ns: 376,
    response_ns: 6,
    ttl_ns: 11,
};

const F: Frame = Frame {
    sampled_ns: 361,
    error_ns: 1,
    arrived_ns: Some(365),
    ready_ns: Some(370),
    quality: Grade::Pass,
};

#[test]
fn silence_never_requires_a_sensor_callback_to_expire() {
    assert_eq!(W.assess(false, None, 360), Ok(Status::Skipped));
    assert_eq!(W.assess(true, None, 369), Ok(Status::Pending));
    assert_eq!(
        W.assess(true, None, 370),
        Ok(Status::Fallback(Reason::Missing))
    );
    let pending = Frame {
        ready_ns: None,
        quality: Grade::Unknown,
        ..F
    };
    assert_eq!(
        W.assess(true, Some(pending), 370),
        Ok(Status::Fallback(Reason::NotReady))
    );
    assert_eq!(W.assess(true, Some(F), 370), Ok(Status::Available));
    let slower = Window {
        response_ns: 7,
        ..W
    };
    assert_eq!(
        slower.assess(true, Some(F), 370),
        Ok(Status::Fallback(Reason::EffectLate))
    );
    let older = Window { ttl_ns: 10, ..W };
    assert_eq!(
        older.assess(true, Some(F), 370),
        Ok(Status::Fallback(Reason::Stale))
    );
}

#[test]
fn uncertainty_and_response_budgets_must_not_wrap() {
    let future = Frame {
        error_ns: MAX_TIME,
        ..F
    };
    assert_eq!(
        W.assess(true, Some(future), 370),
        Err(Error::InvalidTimeline)
    );
    let out = Window {
        response_ns: u64::MAX,
        ..W
    };
    assert_eq!(out.assess(true, None, 370), Err(Error::InvalidTime));
    let max = Window {
        decide_by_ns: MAX_TIME,
        effect_by_ns: MAX_TIME,
        ttl_ns: MAX_TIME,
        ..W
    };
    assert_eq!(
        max.assess(true, Some(F), MAX_TIME - 6),
        Ok(Status::Available)
    );
    assert_eq!(
        max.assess(true, Some(F), MAX_TIME - 5),
        Ok(Status::Fallback(Reason::EffectLate))
    );
}

#[test]
fn an_earlier_observation_does_not_make_a_late_use_valid() {
    let f = Frame {
        ready_ns: Some(365),
        ..F
    };
    for response_ns in 0..=17 {
        for now in 365..=380 {
            let w = Window { response_ns, ..W };
            let verdict = w.assess(true, Some(f), now).unwrap();
            assert_eq!(
                verdict == Status::Available,
                now <= 370 && now + response_ns <= 376
            );
        }
    }
}
