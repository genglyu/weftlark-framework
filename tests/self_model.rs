use weftlark::{
    Grade::{self, Fail as F, Pass as P, Unknown as U},
    self_model::{Decision, Error, Reading, Suggestion, assess},
};

// Same primary column. The other wrist separates 360 from {390, 420} mm.
// Depth separates {360, 390} from 420. Only the acceptance tolerance changes.
const VIEWS: [[[u32; 1]; 3]; 2] = [[[56], [57], [57]], [[7], [7], [8]]];

#[test]
fn precision_changes_the_question_before_the_true_depth_is_known() {
    let near = [[P], [P], [F]];
    let precise = [[P], [F], [F]];
    for (rows, view) in [(near, 1), (precise, 0)] {
        let review = assess(true, &rows, &VIEWS, None).unwrap();
        assert_eq!(review.decision, Decision::Unknown);
        assert_eq!(review.suggestion, Some(Suggestion { view, worst: 0 }));
    }
    let report = Some(Reading { view: 1, report: 7 });
    let review = assess(true, &near, &VIEWS, report).unwrap();
    assert_eq!(
        (review.remaining, review.decision),
        (2, Decision::Common(0))
    );
    assert_eq!(
        assess(true, &precise, &VIEWS, report).unwrap().decision,
        Decision::Unknown
    );
}

#[test]
fn perfect_localization_does_not_finish_an_incomplete_search() {
    let rows = [[F, F], [F, U], [U, P]];
    let views = [[[0], [1], [2]]];
    let review = assess(false, &rows, &views, None).unwrap();
    assert_eq!((review.unproved, review.unexplored), (1, 1));
    assert_eq!(review.suggestion, Some(Suggestion { view: 0, worst: 1 }));

    let received = |complete, report| {
        assess(complete, &rows, &views, Some(Reading { view: 0, report })).unwrap()
    };
    let exhausted = received(false, 0);
    assert_eq!(exhausted.decision, Decision::Unknown);
    assert_eq!(exhausted.unexplored, 1);
    assert_eq!(received(true, 0).decision, Decision::Excluded);
    let timeout = received(true, 1);
    assert_eq!(timeout.decision, Decision::Unknown);
    assert_eq!(timeout.unproved, 1);
    assert_eq!(received(false, 2).decision, Decision::Common(1));
    assert_eq!(received(false, 3).decision, Decision::Conflict);
}

#[test]
fn an_unmodeled_offset_can_select_the_wrong_but_predicted_branch() {
    let rows = [[P], [F]];
    let read = Some(Reading { view: 0, report: 7 });
    let ideal = [[[6], [7]]];
    let calibrated = [[[6, 7], [7, 8]]];
    let narrow = assess(true, &rows, &ideal, read).unwrap();
    assert_eq!(narrow.decision, Decision::Excluded);
    let guarded = assess(true, &rows, &calibrated, read).unwrap();
    assert_eq!(
        (guarded.remaining, guarded.decision),
        (2, Decision::Unknown)
    );
}

#[test]
fn a_body_change_can_remove_a_whole_view_without_removing_other_skills() {
    let rows = [[P, F], [F, P]];
    let hidden = [[0], [0]];
    let visible = [[1], [2]];
    let selected = |views: &[[[u32; 1]; 2]]| {
        assess(true, &rows, views, None)
            .unwrap()
            .suggestion
            .map(|s| s.view)
    };
    assert_eq!(selected(&[visible, visible]), Some(0));
    assert_eq!(selected(&[hidden, visible]), Some(1));
    assert_eq!(selected(&[hidden]), None);
    assert_eq!(selected(&[]), None);
    assert_eq!(
        assess(true, &[[P], [P]], &[hidden], None).unwrap().decision,
        Decision::Common(0)
    );
}

#[test]
fn validate_even_unused_predictions_before_returning_a_result() {
    let read = Some(Reading { view: 0, report: 1 });
    let rows: &[&[Grade]] = &[&[P], &[P]];
    let views: &[&[&[u32]]] = &[&[&[1], &[2]], &[&[3], &[1, 1]]];
    assert_eq!(assess(true, rows, views, read), Err(Error::View));
    assert_eq!(assess(true, rows, &views[..0], read), Err(Error::Reading));
    assert_eq!(assess(true, &rows[..0], views, read), Err(Error::Menu));
}
