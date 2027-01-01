//! Synthetic exposure and depth intervals. Hints only rank observations.
use weftlark::{MAX_TIME, visibility::body::*};

const A: Variant = Variant {
    family: [1; 32],
    context: [2; 32],
    program: [3; 32],
    parameters: [4; 32],
    selection: [5; 32],
};
const B: Variant = Variant {
    context: [6; 32],
    parameters: [7; 32],
    selection: [8; 32],
    ..A
};
const MOUNT: Mount = Mount {
    binding: [9; 32],
    epoch: 2,
};
const LIVE: Installed = Installed {
    variant: A,
    mount: MOUNT,
};
const FRAME: Capture = Capture {
    raw: [10; 32],
    mount: MOUNT,
    start_ns: 13,
    end_ns: 17,
};
const MOTION: Projection = Projection {
    installed: LIVE,
    raw: FRAME.raw,
    state: [11; 32],
    from_ns: 12,
    through_ns: 18,
    ready_ns: 19,
    until_ns: 22,
};

fn guard() -> Guard {
    Guard::new(A, LIVE, 10).unwrap()
}

#[test]
fn one_moving_program_uses_the_selected_local_calibration() {
    let choose = |list: &[Variant]| select(list, A.family, A.context);
    assert_eq!(choose(&[B]), Err(Error::Missing));
    assert_eq!(select(&[A], [12; 32], A.context), Err(Error::Missing));
    assert_eq!(choose(&[A, A]), Err(Error::Ambiguous));
    let rival = Variant {
        parameters: B.parameters,
        ..A
    };
    assert_eq!(choose(&[A, rival]), Err(Error::Ambiguous));

    // The synthetic state moves four depth units during the exposure.
    let offsets = [(A.parameters, 100_u32), (B.parameters, 120)];
    for (body, binding, expected) in [
        (A, MOUNT.binding, Hint::Consistent),
        (B, [13; 32], Hint::Foreground),
    ] {
        let choice = select(&[B, A], A.family, body.context).unwrap();
        assert_eq!(choice.program, A.program);
        let (_, offset) = offsets
            .into_iter()
            .find(|(id, _)| *id == choice.parameters)
            .unwrap();
        let mount = Mount { binding, ..MOUNT };
        let live = Installed {
            variant: body,
            mount,
        };
        let frame = Capture { mount, ..FRAME };
        let projection = Projection {
            installed: live,
            ..MOTION
        };
        let mut g = Guard::new(choice, live, 10).unwrap();
        let view = g.review(20, Some(live), frame, projection).unwrap();
        let sweep = Footprint::Interior([0, 4].map(|travel| offset + travel));
        assert_eq!(view.classify(sweep, Some([101, 103])), expected);
        if body == A {
            // Freezing the pose at exposure start would report a false conflict.
            let frozen = Footprint::Interior([offset; 2]);
            assert_eq!(view.classify(frozen, Some([101, 103])), Hint::Conflict);
        }
    }
}

#[test]
fn loss_or_a_temporary_swap_cannot_be_undone_by_restoring_the_old_installation() {
    let lose = |other| {
        let mut g = guard();
        assert_eq!(g.tick(11, other), Err(Error::Lost));
        assert_eq!(g.review(20, Some(LIVE), FRAME, MOTION), Err(Error::Lost));
    };
    lose(None);
    for mount in [
        Mount {
            binding: [12; 32],
            ..MOUNT
        },
        Mount { epoch: 3, ..MOUNT },
    ] {
        lose(Some(Installed { mount, ..LIVE }));
    }
    let id = [12; 32];
    for variant in [
        Variant { family: id, ..A },
        Variant { context: id, ..A },
        Variant { program: id, ..A },
        Variant {
            parameters: id,
            ..A
        },
        Variant { selection: id, ..A },
    ] {
        let other = Installed { variant, ..LIVE };
        assert!(matches!(Guard::new(A, other, 10), Err(Error::Mismatch)));
        lose(Some(other));
    }
}

#[test]
fn review_checks_continuity_even_for_a_bad_frame() {
    let mut g = guard();
    g.tick(20, Some(LIVE)).unwrap();
    let invalid = Projection {
        state: FRAME.raw,
        ..MOTION
    };
    assert_eq!(g.review(19, Some(LIVE), FRAME, invalid), Err(Error::Lost));
    assert_eq!(g.tick(21, Some(LIVE)), Err(Error::Lost));
}

#[test]
fn provenance_errors_reject_only_the_frame() {
    let mut g = guard();
    let mount = Mount { epoch: 1, ..MOUNT };
    let installed = Installed { variant: B, ..LIVE };
    for (frame, projection) in [
        (Capture { mount, ..FRAME }, MOTION),
        (
            FRAME,
            Projection {
                installed,
                ..MOTION
            },
        ),
        (
            FRAME,
            Projection {
                raw: [12; 32],
                ..MOTION
            },
        ),
        (
            FRAME,
            Projection {
                state: FRAME.raw,
                ..MOTION
            },
        ),
    ] {
        assert_eq!(
            g.review(20, Some(LIVE), frame, projection),
            Err(Error::Mismatch)
        );
    }
    g.review(20, Some(LIVE), FRAME, MOTION).unwrap();
}

#[test]
fn independent_state_must_cover_the_whole_exposure_before_use() {
    assert!(matches!(
        Guard::new(A, LIVE, MAX_TIME + 1),
        Err(Error::Timing)
    ));
    let mut g = guard();
    for [from_ns, start_ns, end_ns, through_ns, ready_ns, until_ns] in [
        [9, 13, 17, 18, 19, 22],
        [14, 13, 17, 18, 19, 22],
        [12, 17, 13, 18, 19, 22],
        [12, 13, 17, 16, 19, 22],
        [12, 13, 17, 18, 17, 22],
        [12, 13, 17, 18, 21, 22],
        [12, 13, 17, 18, 19, 20],
        [12, 13, 17, 18, 19, MAX_TIME + 1],
    ] {
        let frame = Capture {
            start_ns,
            end_ns,
            ..FRAME
        };
        let p = Projection {
            from_ns,
            through_ns,
            ready_ns,
            until_ns,
            ..MOTION
        };
        assert_eq!(g.review(20, Some(LIVE), frame, p), Err(Error::Timing));
    }
    let frame = Capture {
        start_ns: 10,
        end_ns: 20,
        ..FRAME
    };
    let p = Projection {
        from_ns: 10,
        through_ns: 20,
        ready_ns: 20,
        until_ns: MAX_TIME,
        ..MOTION
    };
    g.review(20, Some(LIVE), frame, p).unwrap();
    let instant = Capture {
        start_ns: 20,
        ..frame
    };
    g.review(20, Some(LIVE), instant, p).unwrap();
    assert_eq!(g.tick(MAX_TIME + 1, Some(LIVE)), Err(Error::Lost));
}

#[test]
fn closed_depth_intervals_distinguish_overlap_from_strict_separation() {
    use Footprint::{Boundary, Interior, Outside};
    use Hint::{Conflict, Consistent, Foreground, Uncertain, Unmasked};
    let mut g = guard();
    let view = g.review(20, Some(LIVE), FRAME, MOTION).unwrap();
    assert_eq!(view.classify(Outside, None), Unmasked);
    assert_eq!(view.classify(Outside, Some([2, 1])), Uncertain);
    assert_eq!(view.classify(Boundary, Some([1, 1])), Uncertain);
    assert_eq!(view.classify(Interior([20, 10]), Some([15, 15])), Uncertain);
    for (measurement, expected) in [
        (None, Hint::Projected),
        (Some([0, 9]), Foreground),
        (Some([9, 10]), Uncertain),
        (Some([10, 20]), Consistent),
        (Some([20, 20]), Consistent),
        (Some([20, 21]), Uncertain),
        (Some([9, 21]), Uncertain),
        (Some([21, u32::MAX]), Conflict),
        (Some([15, 14]), Uncertain),
    ] {
        assert_eq!(view.classify(Interior([10, 20]), measurement), expected);
    }
}

#[test]
fn moving_finger_edges_and_width_change_which_pixels_are_certainly_covered() {
    use Footprint::{Boundary, Interior, Outside};
    let depth = [40, 44];
    let finger =
        |x, left: [u32; 2], width| Footprint::span(x, left, left.map(|u| u + width), depth);
    // Opening translates one finger from [4,7] to [7,10] along the image row.
    assert_eq!(finger(5, [4, 4], 3), Interior(depth));
    assert_eq!(finger(5, [7, 7], 3), Outside);
    let moving = [4, 7];
    for (x, expected) in [
        (3, Outside),
        (4, Boundary),
        (5, Boundary),
        (7, Interior(depth)),
        (10, Boundary),
        (11, Outside),
    ] {
        assert_eq!(finger(x, moving, 3), expected);
    }
    let view = guard().review(20, Some(LIVE), FRAME, MOTION).unwrap();
    let reading = Some([31, 32]);
    assert_eq!(
        view.classify(finger(9, moving, 3), reading),
        Hint::Uncertain
    );
    assert_eq!(
        view.classify(finger(9, moving, 6), reading),
        Hint::Foreground
    );
    assert_eq!(view.classify(finger(9, moving, 6), None), Hint::Projected);

    // Invalid bounds cannot even establish that a pixel is outside.
    for (left, right, bounds) in [
        ([3, 2], [6, 7], depth),
        ([2, 3], [7, 6], depth),
        ([4, 5], [3, 6], depth),
        ([2, 7], [3, 6], depth),
        ([2, 3], [5, 6], [44, 40]),
    ] {
        assert_eq!(Footprint::span(0, left, right, bounds), Boundary);
    }
}

#[test]
fn reusing_a_view_rechecks_the_original_exposure_and_mount_epoch() {
    let mut g = guard();
    let view = g.review(20, Some(LIVE), FRAME, MOTION).unwrap();
    assert_eq!(view.capture(), FRAME);
    assert_eq!(view.projection(), MOTION);
    assert_eq!(view.recheck(&mut g, 21, Some(LIVE)), Ok(()));
    assert_eq!(view.recheck(&mut g, 22, Some(LIVE)), Err(Error::Timing));

    let mut restarted = Guard::new(A, LIVE, 20).unwrap();
    assert_eq!(
        view.recheck(&mut restarted, 21, Some(LIVE)),
        Err(Error::Timing)
    );

    let next = Installed {
        mount: Mount { epoch: 3, ..MOUNT },
        ..LIVE
    };
    let mut original = guard();
    let prior = original.review(20, Some(LIVE), FRAME, MOTION).unwrap();
    assert_eq!(
        prior.recheck(&mut original, 21, Some(next)),
        Err(Error::Lost)
    );
    let mut remounted = Guard::new(A, next, 20).unwrap();
    assert_eq!(
        prior.recheck(&mut remounted, 21, Some(next)),
        Err(Error::Mismatch)
    );
}
