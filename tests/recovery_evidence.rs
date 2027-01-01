use weftlark::Grade::{Fail, Pass, Unknown};
use weftlark::recovery::evidence::{Band, Error, forecast};

fn band(low: u32, high: u32) -> Band {
    Band { low, high }
}

fn bounds(b: Band) -> (u32, u32) {
    (b.low, b.high)
}

#[test]
fn forecast_boundaries_and_saturation() {
    assert_eq!(
        bounds(forecast(band(10, 12), None, 3, 0, 2).unwrap()),
        (4, 12)
    );
    assert_eq!(
        bounds(forecast(band(10, 12), None, 0, 0, 2).unwrap()),
        (10, 12)
    );
    assert_eq!(
        bounds(forecast(band(4, 4), Some((band(10, 10), 3)), 100, 4, 2).unwrap()),
        (4, 4)
    );
    assert_eq!(
        bounds(forecast(band(100, 100), None, u32::MAX, 0, u32::MAX).unwrap()),
        (0, 100)
    );
    assert_eq!(
        bounds(
            forecast(
                band(u32::MAX, u32::MAX),
                Some((band(u32::MAX, u32::MAX), u32::MAX)),
                u32::MAX,
                0,
                u32::MAX
            )
            .unwrap()
        ),
        (u32::MAX, u32::MAX)
    );
}

#[test]
fn intersection_conflicts_and_malformed_bands() {
    assert!(matches!(
        forecast(band(9, 8), None, 0, 0, 1),
        Err(Error::Malformed)
    ));
    assert!(matches!(
        forecast(band(8, 9), Some((band(4, 3), 1)), 0, 0, 1),
        Err(Error::Malformed)
    ));
    assert!(matches!(
        forecast(band(101, 101), Some((band(100, 100), 1)), 1, 0, 2),
        Err(Error::Conflict)
    ));
    assert!(matches!(
        forecast(band(90, 90), Some((band(100, 100), 3)), 1, 0, 2),
        Err(Error::Conflict)
    ));
    assert!(matches!(
        forecast(band(1, 3), None, 1, 4, 2),
        Err(Error::Conflict)
    ));
    assert_eq!(
        bounds(forecast(band(95, 105), Some((band(100, 110), 0)), 2, 0, 3).unwrap()),
        (94, 105)
    );
    assert!(matches!(
        forecast(band(95, 99), Some((band(100, 110), 0)), 2, 0, 3),
        Err(Error::Conflict)
    ));
}

#[test]
fn real_slopes_reach_extremes_before_conservative_rounding() {
    // y0=100, d=3, current in [98,99] constrains k to [1/3,2/3].
    // At distance 5 the extrema 290/3 and 295/3 are attained.
    let result = forecast(band(98, 99), Some((band(100, 100), 3)), 2, 0, 2).unwrap();
    assert_eq!(bounds(result), (96, 99));
    for k in [1_u32, 2] {
        let current_numerator = 300 - 3 * k;
        let end_numerator = 300 - 5 * k;
        assert!((98 * 3..=99 * 3).contains(&current_numerator));
        assert!(result.low * 3 <= end_numerator && end_numerator <= result.high * 3);
    }
    assert_eq!(
        bounds(forecast(band(94, 94), Some((band(100, 100), 3)), 2, 0, 2).unwrap()),
        (90, 90)
    );
}

#[test]
fn grades_use_inclusive_lower_bound() {
    assert_eq!(band(10, 12).grade(10), Pass);
    assert_eq!(band(10, 12).grade(12), Unknown);
    assert_eq!(band(10, 12).grade(13), Fail);
    assert_eq!(band(12, 12).grade(12), Pass);
}

#[test]
fn best_local_matches_enumerated_exact_readings() {
    use weftlark::recovery::evidence::best_local_lower;

    // Enumerate all possible integer current readings. For a reading above
    // the floor, each integer initial value fixes the real rate exactly.
    // At the floor every future reading is also the floor.
    for low in 0..=6 {
        for high in low..=6 {
            for old_low in 0..=6 {
                for old_high in old_low..=6 {
                    for span in 0..=3_u32 {
                        for rate in 0..=3_u32 {
                            for remaining in 0..=3_u32 {
                                let floor = 2;
                                let mut best = None;
                                for now in low.max(floor)..=high {
                                    let mut worst = None;
                                    for old in old_low.max(floor)..=old_high {
                                        if old < now || old - now > rate * span {
                                            continue;
                                        }
                                        if span == 0 && old != now {
                                            continue;
                                        }
                                        let endpoint = if now == floor {
                                            floor
                                        } else if span == 0 {
                                            now.saturating_sub(rate * remaining).max(floor)
                                        } else {
                                            let numerator = i64::from(now * span)
                                                - i64::from((old - now) * remaining);
                                            numerator
                                                .div_euclid(i64::from(span))
                                                .max(i64::from(floor))
                                                as u32
                                        };
                                        worst =
                                            Some(worst.map_or(endpoint, |v: u32| v.min(endpoint)));
                                    }
                                    if let Some(worst) = worst {
                                        best = Some(best.map_or(worst, |v: u32| v.max(worst)));
                                    }
                                }
                                let got = best_local_lower(
                                    band(low, high),
                                    Some((band(old_low, old_high), span)),
                                    remaining,
                                    floor,
                                    rate,
                                );
                                match best {
                                    Some(want) => assert_eq!(
                                        got,
                                        Ok(want),
                                        "current={low}..{high}, old={old_low}..{old_high}, span={span}, rate={rate}, remaining={remaining}"
                                    ),
                                    None => assert_eq!(got, Err(Error::Conflict)),
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    assert_eq!(best_local_lower(band(10, 12), None, 3, 0, 2), Ok(6));
    assert_eq!(
        best_local_lower(band(9, 8), None, 3, 0, 2),
        Err(Error::Malformed)
    );
}

#[test]
fn covered_prefix_extremes_and_errors() {
    use weftlark::recovery::evidence::covered_prefix;
    assert_eq!(covered_prefix(band(10, 10), None, 0, 0, 2, 10), Ok(Some(0)));
    assert_eq!(covered_prefix(band(9, 10), None, 0, 0, 2, 10), Ok(None));
    assert_eq!(
        covered_prefix(band(10, 10), None, 100, 0, 2, 10),
        Ok(Some(0))
    );
    assert_eq!(
        covered_prefix(band(10, 10), None, 100, 0, 2, 5),
        Ok(Some(2))
    );
    assert_eq!(
        covered_prefix(band(10, 10), None, u32::MAX, 4, u32::MAX, 4),
        Ok(Some(u32::MAX))
    );
    assert_eq!(
        covered_prefix(band(u32::MAX, u32::MAX), None, u32::MAX, 0, u32::MAX, 1),
        Ok(Some(0))
    );
    assert_eq!(
        covered_prefix(band(4, 4), Some((band(10, 10), 3)), 100, 4, 2, 4),
        Ok(Some(100))
    );
    assert_eq!(
        covered_prefix(band(4, 3), None, 0, 0, 0, 0),
        Err(Error::Malformed)
    );
    assert_eq!(
        covered_prefix(band(5, 5), Some((band(9, 8), 1)), 0, 0, 0, 0),
        Err(Error::Malformed)
    );
    assert_eq!(
        covered_prefix(band(5, 5), Some((band(4, 4), 1)), 0, 0, 1, 0),
        Err(Error::Conflict)
    );
}

#[test]
fn covered_prefix_matches_small_domain_trajectory_enumeration() {
    use weftlark::recovery::evidence::covered_prefix;
    // For integer interval endpoints the extrema occur at integer initial
    // values and integer current values. Above the floor these determine
    // the rate exactly. At the floor all future values remain there.
    for low in 0..=5 {
        for high in low..=5 {
            for old_low in 0..=5 {
                for old_high in old_low..=5 {
                    for span in 0..=3_u32 {
                        for rate in 0..=3_u32 {
                            for required in 0..=6_u32 {
                                let mut worst_numerator: [Option<(i64, i64)>; 5] = [None; 5];
                                for now in low.max(2)..=high {
                                    for old in old_low.max(2)..=old_high {
                                        if old < now || old - now > rate * span {
                                            continue;
                                        }
                                        for (d, worst) in worst_numerator.iter_mut().enumerate() {
                                            let den = i64::from(span.max(1));
                                            let n = if now == 2 {
                                                2 * den
                                            } else if span == 0 {
                                                (i64::from(now) - i64::from(rate) * d as i64).max(2)
                                            } else {
                                                (i64::from(now * span)
                                                    - i64::from(old - now) * d as i64)
                                                    .max(2 * den)
                                            };
                                            if worst.is_none_or(|(v, q)| n * q < v * den) {
                                                *worst = Some((n, den));
                                            }
                                        }
                                    }
                                }
                                let expected = if worst_numerator[0].is_none() {
                                    Err(Error::Conflict)
                                } else {
                                    let mut prefix = None;
                                    for (d, worst) in worst_numerator.iter().enumerate() {
                                        let (n, den) = worst.unwrap();
                                        if n < i64::from(required) * den {
                                            break;
                                        }
                                        prefix = Some(d as u32);
                                    }
                                    Ok(prefix)
                                };
                                assert_eq!(
                                    covered_prefix(
                                        band(low, high),
                                        Some((band(old_low, old_high), span)),
                                        4,
                                        2,
                                        rate,
                                        required
                                    ),
                                    expected,
                                    "current={low}..{high}, old={old_low}..{old_high}, span={span}, rate={rate}, required={required}"
                                );
                            }
                        }
                    }
                }
            }
        }
    }
}
