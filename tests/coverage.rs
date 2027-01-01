use weftlark::{
    Grade::{self, Fail as F, Pass as P, Unknown as U},
    coverage::{Error, Menu},
};

#[test]
fn keep_the_current_plan_only_while_it_qualifies() {
    let checks = [[P, P, P, F], [U, P, P, P]];
    let full = Menu::new(&checks, Some(2), None).unwrap();
    assert!(full.eligible().eq([1, 2]));
    assert_eq!(full.choice(), Some(2));

    for current in [None, Some(0), Some(3)] {
        assert_eq!(Menu::new(&checks, current, None).unwrap().choice(), Some(1));
    }
}

#[test]
fn retaining_a_subset_does_not_renumber_or_waive_checks() {
    let checks = [[P, U, P]];
    let kept = |mask| Menu::new(&checks, Some(0), Some(mask)).unwrap();
    let alternate = kept(&[false, true, true]);
    assert!(alternate.eligible().eq([2]));
    assert_eq!(alternate.choice(), Some(2));
    assert_eq!(kept(&[false, true, false]).choice(), None);
    assert_eq!(kept(&[false; 3]).choice(), None);
}

#[test]
fn reject_malformed_input_even_when_the_first_plan_passes() {
    let rows: &[&[Grade]] = &[&[P, F], &[P]];
    for bad in [&rows[..0], &[&[][..]][..], rows] {
        assert_eq!(Menu::new(bad, None, None).unwrap_err(), Error::Checks);
    }
    let valid = &rows[..1];
    assert_eq!(Menu::new(valid, Some(2), None).unwrap_err(), Error::Current);
    let bad = Menu::new(valid, Some(0), Some(&[true]));
    assert_eq!(bad.unwrap_err(), Error::Retain);
}
