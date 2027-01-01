use weftlark::{
    Digest, Grade,
    Grade::{Fail, Pass, Unknown},
    MAX_TIME,
    residual::Band,
    sampling::{
        Frame, Window,
        discrimination::{
            Alternative, Checks, Contrast, Error, Finding, Question, Reading, compare, preview,
        },
    },
};

const fn band(low: i32, high: i32) -> Band {
    Band { low, high }
}

const fn row(condition: Grade, predicted: &[Band]) -> Alternative<'_> {
    Alternative {
        predicted,
        condition,
    }
}

fn finding(remaining: usize, condition: Grade) -> Result<Finding, Error> {
    Ok(Finding {
        remaining,
        condition,
    })
}

const ROWS: &[Alternative<'_>] = &[
    row(Pass, &[band(99, 101), band(2, 4)]),
    row(Fail, &[band(99, 101), band(7, 9)]),
];

#[test]
fn additional_channel_separates_predictions_but_uncertain_reading_can_span_both() {
    let position = [
        row(Pass, &ROWS[0].predicted[..1]),
        row(Fail, &ROWS[1].predicted[..1]),
    ];
    assert_eq!(preview(&position), Ok(Contrast::Overlap));
    assert_eq!(preview(ROWS), Ok(Contrast::Separated));
    let read = |lo, hi| compare(ROWS, &[band(100, 100), band(lo, hi)]);
    assert_eq!(read(4, 6), finding(1, Pass));
    assert_eq!(read(5, 7), finding(1, Fail));
    assert_eq!(read(4, 7), finding(2, Unknown));
    assert_eq!(read(5, 6), Err(Error::Conflict));
    assert_eq!(
        compare(ROWS, &[band(102, 102), band(2, 9)]),
        Err(Error::Conflict)
    );
}

#[test]
fn a_smaller_change_hidden_by_rounding_can_reverse_the_delivery_decision() {
    // Paired replay, seed 20270302 B045. Compare the two reported endpoints
    // and slip in hundredths after a loaded move from 101 to 102 mm.
    // These offline alternatives concern carrying on to 180 mm at 1 mm/s.
    let unchanged = [band(36, 36), band(44, 44), band(42, 42)];
    let obvious = [band(34, 34), band(42, 42), band(44, 44)];
    let coarse = [row(Pass, &unchanged), row(Fail, &obvious)];
    assert_eq!(preview(&coarse), Ok(Contrast::Separated));
    assert_eq!(compare(&coarse, &unchanged), finding(1, Pass));

    // Rates 0.001 and 0.002 per mm leave the same observable prefix.
    // Only the former lets the item reach the destination.
    let expanded = [
        coarse[0],
        coarse[1],
        row(Pass, &unchanged),
        row(Fail, &unchanged),
    ];
    assert_eq!(preview(&expanded), Ok(Contrast::Overlap));
    assert_eq!(compare(&expanded, &unchanged), finding(3, Unknown));
    assert_eq!(compare(&expanded, &obvious), finding(1, Fail));
    // Recorded outcomes alone cannot establish that the model is complete.
    let incomplete = Checks {
        model: Unknown,
        ..GOOD
    };
    assert_eq!(
        Question::open(ID, &coarse, W, true, incomplete).unwrap_err(),
        Error::Model
    );
}

#[test]
fn overlapping_rows_do_not_vote_or_erase_an_unknown() {
    let bands = [[band(0, 2)], [band(2, 4)], [band(2, 5)]];
    let a = row(Pass, &bands[0]);
    let b = row(Fail, &bands[1]);
    let u = row(Unknown, &bands[2]);
    let at_edge = [band(2, 2)];
    assert_eq!(preview(&[a, a]), Ok(Contrast::Common(Pass)));
    assert_eq!(preview(&[b]), Ok(Contrast::Common(Fail)));
    assert_eq!(preview(&[u]), Ok(Contrast::Unresolved));
    assert_eq!(preview(&[a, b]), Ok(Contrast::Overlap));
    for rows in [[a, b, a, a], [b, a, a, a], [a, a, a, b]] {
        assert_eq!(compare(&rows, &at_edge), finding(4, Unknown));
        assert_eq!(compare(&rows, &[band(0, 1)]), finding(3, Pass));
    }
    let rows = [a, b, u];
    assert_eq!(preview(&rows), Ok(Contrast::Unresolved));
    assert_eq!(compare(&rows, &at_edge), finding(3, Unknown));
    assert_eq!(compare(&rows, &[band(1, 1)]), finding(1, Pass));
    assert_eq!(compare(&rows, &[band(3, 3)]), finding(2, Unknown));
    assert_eq!(compare(&rows, &[band(5, 5)]), finding(1, Unknown));
}

#[test]
fn a_reading_must_match_all_coordinates_of_the_same_row() {
    let mut left = [band(i32::MIN, i32::MAX); 513];
    left[0] = band(i32::MIN, i32::MIN);
    left[512] = band(i32::MAX, i32::MAX);
    let mut right = left;
    right.swap(0, 512);
    let mut rows = vec![row(Pass, &left); 512];
    rows.push(row(Fail, &right));
    assert_eq!(preview(&rows), Ok(Contrast::Separated));
    let mut measured = left;
    measured[0] = band(i32::MIN, i32::MAX);
    assert_eq!(compare(&rows, &measured), finding(512, Pass));
    measured[512] = band(i32::MIN, i32::MAX);
    assert_eq!(compare(&rows, &measured), finding(513, Unknown));
    measured[0] = left[0];
    measured[512] = right[512];
    assert_eq!(compare(&rows, &measured), Err(Error::Conflict));
    assert_eq!(compare(&rows, &measured[..512]), Err(Error::Shape));
}

#[test]
fn malformed_rows_cannot_be_hidden_by_an_unknown_or_an_unmatched_prediction() {
    let reading = [band(0, 0)];
    let u = row(Unknown, &reading);
    for rows in [
        &[][..],
        &[row(Pass, &[])],
        &[u, ROWS[0]],
        &[u, row(Fail, &[band(3, 2)])],
    ] {
        assert_eq!(preview(rows), Err(Error::Shape));
        assert_eq!(compare(rows, &reading), Err(Error::Shape));
        assert_eq!(
            Question::open(ID, rows, W, false, GOOD).unwrap_err(),
            Error::Shape
        );
    }
    for values in [&[][..], &reading, &[band(100, 100), band(4, 2)]] {
        assert_eq!(compare(ROWS, values), Err(Error::Shape));
    }
}

const ID: Digest = [1; 32];
const GOOD: Checks = Checks {
    model: Pass,
    path: Pass,
    fallback: Pass,
};
const W: Window = Window {
    opened_ns: 10,
    decide_by_ns: 20,
    effect_by_ns: 25,
    response_ns: 5,
    ttl_ns: 10,
};
const READING: Reading<'_> = Reading {
    question: ID,
    timing: Frame {
        sampled_ns: 14,
        error_ns: 2,
        arrived_ns: Some(16),
        ready_ns: Some(17),
        quality: Pass,
    },
    values: &[band(100, 100), band(3, 3)],
};

fn passive(window: Window) -> Question<'static> {
    Question::open(ID, ROWS, window, false, GOOD).unwrap()
}

#[test]
fn a_valid_acquisition_can_still_fail_disagree_or_contradict_the_model() {
    let finish = |values: &[Band]| {
        let reading = Reading { values, ..READING };
        passive(W).finish(Some(ID), 17, GOOD, None, Some(reading))
    };
    assert_eq!(finish(ROWS[1].predicted), finding(1, Fail));
    assert_eq!(finish(&[band(99, 99), band(4, 7)]), finding(2, Unknown));
    assert_eq!(finish(&[band(99, 99), band(5, 6)]), Err(Error::Conflict));
    assert_eq!(finish(&[band(99, 99)]), Err(Error::Shape));
}

#[test]
fn model_path_and_fallback_are_required_both_before_acquisition_and_at_use() {
    for grade in [Unknown, Fail] {
        for (checks, error) in [
            (
                Checks {
                    model: grade,
                    ..GOOD
                },
                Error::Model,
            ),
            (
                Checks {
                    path: grade,
                    ..GOOD
                },
                Error::Path,
            ),
            (
                Checks {
                    fallback: grade,
                    ..GOOD
                },
                Error::Fallback,
            ),
        ] {
            assert_eq!(
                Question::open(ID, ROWS, W, false, checks).unwrap_err(),
                error
            );
            assert_eq!(
                passive(W).finish(Some(ID), 17, checks, None, Some(READING)),
                Err(error)
            );
        }
    }
}

#[test]
fn a_reading_cannot_revive_a_revoked_or_replaced_question() {
    let next = [2; 32];
    for current in [None, Some(next)] {
        assert_eq!(
            passive(W).finish(current, 17, GOOD, None, Some(READING)),
            Err(Error::Obsolete)
        );
    }
    let successor = Question::open(next, ROWS, W, false, GOOD).unwrap();
    assert_eq!(
        successor.finish(Some(next), 17, GOOD, None, Some(READING)),
        Err(Error::Obsolete)
    );
}

#[test]
fn active_requires_confirmed_effect_strictly_before_the_earliest_sample() {
    // Sampling covers [12,16]. A command without a confirmed change supplies None.
    let finish = |active, effect| {
        Question::open(ID, ROWS, W, active, GOOD).unwrap().finish(
            Some(ID),
            17,
            GOOD,
            effect,
            Some(READING),
        )
    };
    assert_eq!(finish(false, None), finding(1, Pass));
    assert_eq!(finish(false, Some(11)), Err(Error::Effect));
    for effect in [None, Some(9), Some(12), Some(13), Some(u64::MAX)] {
        assert_eq!(finish(true, effect), Err(Error::Effect));
    }
    for effect in [10, 11] {
        assert_eq!(finish(true, Some(effect)), finding(1, Pass));
    }
}

#[test]
fn opening_requires_time_for_the_chosen_method_and_response() {
    for window in [
        Window {
            decide_by_ns: 10,
            ..W
        },
        Window {
            response_ns: 15,
            ..W
        },
    ] {
        assert!(Question::open(ID, ROWS, window, false, GOOD).is_ok());
        assert_eq!(
            Question::open(ID, ROWS, window, true, GOOD).unwrap_err(),
            Error::Sample
        );
    }
    for window in [
        Window { opened_ns: 21, ..W },
        Window {
            effect_by_ns: 19,
            ..W
        },
        Window {
            response_ns: 16,
            ..W
        },
        Window { ttl_ns: 0, ..W },
        Window {
            decide_by_ns: u64::MAX,
            ..W
        },
    ] {
        assert_eq!(
            Question::open(ID, ROWS, window, false, GOOD).unwrap_err(),
            Error::Sample
        );
    }
}

#[test]
fn decision_and_effect_cutoffs_are_inclusive_but_lifetime_from_lower_bound_is_exclusive() {
    let check = |window, now| passive(window).finish(Some(ID), now, GOOD, None, Some(READING));
    assert_eq!(check(W, 20), finding(1, Pass));
    assert_eq!(
        check(
            Window {
                effect_by_ns: 26,
                ..W
            },
            21
        ),
        Err(Error::Sample)
    );
    assert_eq!(
        check(
            Window {
                decide_by_ns: 21,
                ..W
            },
            21
        ),
        Err(Error::Sample)
    );
    assert_eq!(check(Window { ttl_ns: 9, ..W }, 20), finding(1, Pass));
    assert_eq!(check(Window { ttl_ns: 8, ..W }, 20), Err(Error::Sample));
    assert_eq!(check(W, 16), Err(Error::Sample));
}

#[test]
fn missing_invalid_and_low_quality_frames_never_reach_comparison() {
    assert_eq!(
        passive(W).finish(Some(ID), 17, GOOD, None, None),
        Err(Error::Sample)
    );
    let f = READING.timing;
    for timing in [
        Frame {
            sampled_ns: 11,
            ..f
        },
        Frame { sampled_ns: 1, ..f },
        Frame {
            arrived_ns: Some(15),
            ..f
        },
        Frame {
            ready_ns: Some(15),
            ..f
        },
        Frame {
            ready_ns: None,
            quality: Unknown,
            ..f
        },
        Frame {
            quality: Unknown,
            ..f
        },
        Frame { quality: Fail, ..f },
    ] {
        let reading = Reading { timing, ..READING };
        assert_eq!(
            passive(W).finish(Some(ID), 17, GOOD, None, Some(reading)),
            Err(Error::Sample)
        );
    }
}

#[test]
fn latest_wire_time_allows_a_last_sample_without_wrapping() {
    let window = Window {
        opened_ns: MAX_TIME - 1,
        decide_by_ns: MAX_TIME,
        effect_by_ns: MAX_TIME,
        response_ns: 0,
        ttl_ns: MAX_TIME,
    };
    let reading = Reading {
        timing: Frame {
            sampled_ns: MAX_TIME,
            error_ns: 0,
            arrived_ns: Some(MAX_TIME),
            ready_ns: Some(MAX_TIME),
            quality: Pass,
        },
        ..READING
    };
    let active = |w| Question::open(ID, ROWS, w, true, GOOD);
    assert_eq!(
        active(window)
            .unwrap()
            .finish(Some(ID), MAX_TIME, GOOD, Some(MAX_TIME - 1), Some(reading)),
        finding(1, Pass)
    );
    let last = Window {
        opened_ns: MAX_TIME,
        ..window
    };
    assert_eq!(active(last).unwrap_err(), Error::Sample);
    assert_eq!(
        passive(last).finish(Some(ID), MAX_TIME, GOOD, None, Some(reading)),
        finding(1, Pass)
    );
    assert_eq!(
        passive(last).finish(Some(ID), u64::MAX, GOOD, None, Some(reading)),
        Err(Error::Sample)
    );
}
