use weftlark::residual::{Band, Error, Frame, Reason, Receipt, Status, Window};

const W: Window = Window {
    issued_ns: 0,
    at_ns: 1,
    ends_ns: 2,
    from_ns: 3,
    through_ns: 5,
    until_ns: 7,
};
const P: Band = Band { low: -2, high: 2 };
const R: Option<Receipt> = Some(Receipt { ack_ns: Some(1) });
const F: Frame<'static> = Frame {
    sampled_ns: 4,
    error_ns: 1,
    ready_ns: 5,
    bands: Some(&[P]),
};

#[test]
fn every_coordinate_must_be_covered_and_one_disjoint_coordinate_is_decisive() {
    let p = [P; 513];
    let mut m = p;
    m[0].high = 3;
    let measure = |values: &[Band]| {
        W.assess(
            &p,
            R,
            Some(Frame {
                bands: Some(values),
                ..F
            }),
            5,
        )
    };
    assert_eq!(measure(&m), Ok(Status::Inconclusive(Reason::Overlap)));
    m[512] = Band {
        low: i32::MIN,
        high: -3,
    };
    assert_eq!(measure(&m), Ok(Status::Contradicted));
    assert_eq!(measure(&m[..512]), Err(Error::WrongChannels));
    m[511] = Band { low: 4, high: 3 };
    assert_eq!(measure(&m), Err(Error::InvalidBands));
}

#[test]
fn time_uncertainty_and_deadline_are_distinct() {
    assert_eq!(W.assess(&[P], R, Some(F), 5), Ok(Status::Consistent));
    assert_eq!(
        W.assess(&[P], R, Some(F), 7),
        Ok(Status::Inconclusive(Reason::Late))
    );
    let too_early = Frame { sampled_ns: 3, ..F };
    assert_eq!(
        W.assess(&[P], R, Some(too_early), 5),
        Ok(Status::Inconclusive(Reason::Timing))
    );
    for sample in [0, u64::MAX] {
        assert_eq!(
            W.assess(
                &[P],
                R,
                Some(Frame {
                    sampled_ns: sample,
                    ..F
                }),
                5
            ),
            Err(Error::InvalidTimeline)
        );
    }
}

#[test]
fn no_receipt_cannot_credit_the_model() {
    let pending = Some(Receipt { ack_ns: None });
    assert_eq!(
        W.assess(&[P], pending, Some(F), 6),
        Ok(Status::Pending(Reason::Unconfirmed))
    );
    assert_eq!(
        W.assess(&[P], pending, Some(F), 7),
        Ok(Status::Inconclusive(Reason::Unconfirmed))
    );
    assert_eq!(W.assess(&[P], None, Some(F), 5), Err(Error::WrongFrame));
    assert_eq!(
        W.assess(&[P], R, None, 7),
        Ok(Status::Inconclusive(Reason::Missing))
    );
}

#[test]
fn exhaustive_small_integer_intervals_match_point_sets() {
    let ranges: Vec<_> = (-5..=5)
        .flat_map(|low| (low..=5).map(move |high| Band { low, high }))
        .collect();
    for &p in &ranges {
        for &m in &ranges {
            let covered = |v| (p.low..=p.high).contains(&v);
            let expected = if (m.low..=m.high).all(covered) {
                Status::Consistent
            } else if (m.low..=m.high).any(covered) {
                Status::Inconclusive(Reason::Overlap)
            } else {
                Status::Contradicted
            };
            let measure = [m];
            assert_eq!(
                W.assess(
                    &[p],
                    R,
                    Some(Frame {
                        bands: Some(&measure),
                        ..F
                    }),
                    5
                ),
                Ok(expected)
            );
        }
    }
}
