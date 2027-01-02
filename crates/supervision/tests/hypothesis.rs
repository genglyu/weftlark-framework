use weftlark::{Grade, Grade::*, Id, MAX_TIME};
use weftlark_supervision::hypothesis::{Error::*, Finding::*, *};

fn id(name: &str) -> Id {
    Id::new(name).unwrap()
}

fn key() -> Key {
    Key {
        question: id("stop"),
        snapshot: id("sample-6"),
        phase: id("coast"),
        roster: id("models-2"),
    }
}

fn substitutions(value: Id) -> [Key; 4] {
    let mut keys = [key(); 4];
    keys[0].question = value;
    keys[1].snapshot = value;
    keys[2].phase = value;
    keys[3].roster = value;
    keys
}

fn plan<'a>(cases: &'a [Id], methods: &'a [Id], actions: &'a [Id]) -> Plan<'a> {
    Plan {
        key: key(),
        from_ns: 4,
        until_ns: 7,
        closed: true,
        cases,
        methods,
        actions,
    }
}

fn judgments<const N: usize>(actions: [Id; N], grades: [Grade; N]) -> [Judgment; N] {
    std::array::from_fn(|i| Judgment {
        action: actions[i],
        grade: grades[i],
    })
}

fn claim(case: Id, method: Id, judgments: &[Judgment]) -> Claim<'_> {
    Claim {
        case,
        method,
        record: id(&format!("{case}.{method}")),
        scope: Pass,
        fit: Pass,
        prediction: Pass,
        judgments,
    }
}

fn row<'a>(id: Id, claims: &'a [Claim<'a>]) -> Case<'a> {
    Case {
        id,
        key: key(),
        excluded_by: None,
        claims,
    }
}

#[test]
fn invalid_plan_precedes_obsolescence_and_missing_input() {
    let names = [id("a"), id("b")];
    let p = plan(&names, &names, &names);
    let reject = |bad: Plan<'_>| {
        assert_eq!(bad.review(None, 0, &[], id("c")).unwrap_err(), Invalid);
    };
    for key in substitutions(Id::default()) {
        reject(Plan { key, ..p });
    }
    for until_ns in [4, 3, MAX_TIME + 1] {
        reject(Plan { until_ns, ..p });
    }
    for axis in [
        &[][..],
        &[Id::default(), names[1]],
        &[names[0]; 2],
        &[names[1], names[0]],
    ] {
        reject(Plan { cases: axis, ..p });
        reject(Plan { methods: axis, ..p });
        reject(Plan { actions: axis, ..p });
    }
}

#[test]
fn each_live_binding_and_each_row_must_match_even_across_phases() {
    let cases = [id("contact")];
    let methods = [id("simple")];
    let actions = [id("hold")];
    let p = plan(&cases, &methods, &actions);
    let answers = judgments(actions, [Pass]);
    let claims = [claim(cases[0], methods[0], &answers)];
    let r = row(cases[0], &claims);
    let rows = [r];
    let action = actions[0];
    let live = Some(p.key);
    for key in substitutions(id("impact")) {
        assert_eq!(p.review(Some(key), 4, &rows, action).unwrap_err(), Obsolete);
        let stale = Case { key, ..r };
        assert_eq!(p.review(live, 4, &[stale], action).unwrap_err(), Matrix);
    }
    let other = id("missing");
    assert_eq!(p.review(None, 7, &[], other).unwrap_err(), Obsolete);
    assert_eq!(p.review(live, 7, &[], other).unwrap_err(), Time);
    assert_eq!(p.review(live, 4, &[], other).unwrap_err(), Matrix);
    assert_eq!(p.review(live, 4, &rows, other).unwrap_err(), Action);
    for now in [3, 7, MAX_TIME, u64::MAX] {
        assert_eq!(p.review(live, now, &rows, action).unwrap_err(), Time);
    }
    for (from_ns, until_ns) in [(0, 1), (4, 7), (MAX_TIME - 1, MAX_TIME)] {
        let window = Plan {
            from_ns,
            until_ns,
            ..p
        };
        let review = |now| window.review(live, now, &rows, action);
        for now in [from_ns, until_ns - 1] {
            assert_eq!(review(now).unwrap().summarize().0, Status::Supported);
        }
        assert_eq!(review(until_ns).unwrap_err(), Time);
    }
}

#[test]
fn check_all_rows_methods_records_and_columns_even_when_excluded() {
    let cases = [id("contact"), id("free")];
    let methods = [id("full"), id("simple")];
    let actions = [id("hold-left"), id("hold_left")];
    let p = plan(&cases, &methods, &actions);
    let answers = judgments(actions, [Pass, Unknown]);
    let [left, right] = answers;
    let [first, last] = cases.map(|case| methods.map(|method| claim(case, method, &answers)));
    let a = row(cases[0], &first);
    let mut b = row(cases[1], &last);
    b.excluded_by = Some(id("witness"));
    let check = |rows: &[Case<'_>]| p.review(Some(p.key), 4, rows, actions[0]).err();
    assert_eq!(check(&[a, b]), None);
    for rows in [&[a][..], &[a, b, b], &[b, a], &[a, a]] {
        assert_eq!(check(rows), Some(Matrix));
    }
    let reject = |bad: Case<'_>| assert_eq!(check(&[a, bad]), Some(Matrix));
    reject(Case { id: a.id, ..b });
    reject(Case {
        excluded_by: Some(Id::default()),
        ..b
    });
    let [x, y] = last;
    for claims in [&[x][..], &[x, y, y], &[y, x], &[x, x]] {
        reject(Case { claims, ..b });
    }
    let reject_claim = |bad: Claim<'_>| {
        reject(Case {
            claims: &[x, bad],
            ..b
        })
    };
    reject_claim(Claim { case: a.id, ..y });
    reject_claim(Claim {
        method: x.method,
        ..y
    });
    reject_claim(Claim {
        record: Id::default(),
        ..y
    });
    for judgments in [
        &[left][..],
        &[left, right, right],
        &[right, left],
        &[left, left],
    ] {
        reject_claim(Claim { judgments, ..y });
    }
}

#[test]
fn different_methods_can_support_one_action_but_cannot_mix_action_columns() {
    let cases = [id("contact"), id("free")];
    let methods = [id("full"), id("simple")];
    let actions = [id("left"), id("right"), id("wait")];
    let p = plan(&cases, &methods, &actions);
    let [a, b] = cases;
    let [full, simple] = methods;
    let left = judgments(actions, [Pass, Fail, Pass]);
    let right = judgments(actions, [Fail, Pass, Pass]);
    let silent = judgments(actions, [Unknown; 3]);
    let first = [claim(a, full, &left), claim(a, simple, &silent)];
    let second = [claim(b, full, &silent), claim(b, simple, &right)];
    let rows = [row(a, &first), row(b, &second)];
    for (action, findings, status) in [
        (actions[0], [Support, Against], Status::Opposed),
        (actions[1], [Against, Support], Status::Opposed),
        (actions[2], [Support, Support], Status::Supported),
    ] {
        let review = p.review(Some(p.key), 4, &rows, action).unwrap();
        assert!(review.findings().eq(cases.into_iter().zip(findings)));
        assert_eq!(review.summarize().0, status);
    }
    let open = Plan { closed: false, ..p };
    let review = open.review(Some(p.key), 4, &rows, actions[2]).unwrap();
    let (status, counts) = review.summarize();
    assert_eq!((status, counts.support), (Status::Open, 2));
}

#[test]
fn unqualified_methods_neither_endorse_nor_veto_nor_exclude_a_case() {
    let cases = [id("contact")];
    let methods = [id("simple")];
    let actions = [id("fast"), id("slow")];
    let p = plan(&cases, &methods, &actions);
    let answers = judgments(actions, [Fail, Pass]);
    let c = claim(cases[0], methods[0], &answers);
    assert!(c.qualified());
    for grade in [Fail, Unknown] {
        for bad in [
            Claim { scope: grade, ..c },
            Claim { fit: grade, ..c },
            Claim {
                prediction: grade,
                ..c
            },
        ] {
            assert!(!bad.qualified());
            let claims = [bad];
            let rows = [row(cases[0], &claims)];
            for action in actions {
                let review = p.review(Some(p.key), 4, &rows, action).unwrap();
                assert!(review.findings().eq([(cases[0], Gap)]));
                assert_eq!(review.summarize().0, Status::Open);
            }
        }
    }
}

#[test]
fn same_case_conflict_survives_a_majority_and_precedes_opposition_and_gaps() {
    let cases = [id("a"), id("b"), id("c")];
    let methods = [id("full"), id("simple"), id("third")];
    let actions = [id("hold")];
    let p = plan(&cases, &methods, &actions);
    let yes = judgments(actions, [Pass]);
    let no = judgments(actions, [Fail]);
    let unknown = judgments(actions, [Unknown]);
    let [a, b, c] = cases;
    let mut majority = methods.map(|m| claim(a, m, &yes));
    majority[2].judgments = &no;
    let against = methods.map(|m| claim(b, m, &no));
    let gap = methods.map(|m| claim(c, m, &unknown));
    let mut rows = [row(a, &majority), row(b, &against), row(c, &gap)];
    let check = |rows: &[Case<'_>], expected, findings: [Finding; 3]| {
        let review = p.review(Some(p.key), 4, rows, actions[0]).unwrap();
        assert!(review.findings().eq(cases.into_iter().zip(findings)));
        let (status, counts) = review.summarize();
        assert_eq!(status, expected);
        counts
    };
    let counts = check(&rows, Status::Conflict, [Conflict, Against, Gap]);
    assert_eq!((counts.conflict, counts.against, counts.gap), (1, 1, 1));
    rows[0].excluded_by = Some(id("exclude-a"));
    check(&rows, Status::Opposed, [Excluded, Against, Gap]);
    rows[1].excluded_by = Some(id("exclude-b"));
    check(&rows, Status::Open, [Excluded, Excluded, Gap]);
    rows[2].excluded_by = Some(id("exclude-c"));
    let counts = check(&rows, Status::Empty, [Excluded; 3]);
    assert_eq!(counts.excluded, 3);
}

fn trial_group(start: Id, grades: [(Grade, Grade); 4]) -> [ResultRow; 4] {
    std::array::from_fn(|i| ResultRow {
        plan: id("holdout"),
        start,
        version: id(&format!("v{i}")),
        run: id(&format!("run{i}")),
        truth: grades[i].0,
        verdict: grades[i].1,
    })
}

#[test]
fn retain_the_union_of_old_successes_and_separate_unknowns_and_confirmations() {
    let starts = ["a", "b", "c", "d", "e", "f", "g", "h"].map(id);
    let versions = ["v0", "v1", "v2", "v3"].map(id);
    let history = History {
        plan: id("holdout"),
        starts: &starts,
        versions: &versions,
    };
    let pp = (Pass, Pass);
    let pu = (Pass, Unknown);
    let ff = (Fail, Fail);
    let fp = (Fail, Pass);
    let up = (Unknown, Pass);
    let scores = [
        [pp, ff, up, up], // Only the oldest succeeded, now unknown.
        [ff, pp, ff, fp], // Lost despite a positive verdict.
        [ff, fp, ff, pu], // Rescued but unconfirmed.
        [up, ff, ff, pp], // Old truth unresolved.
        [pu, fp, ff, pp], // Old truth and positive verdict were on different runs.
        [ff, ff, pp, pu], // Lost confirmation alone.
        [pp, pp, pp, pp], // Three prior successes count once.
        [ff, ff, ff, pp], // Confirmed rescue.
    ];
    let groups: [_; 8] = std::array::from_fn(|i| trial_group(starts[i], scores[i]));
    assert_eq!(
        history.compare(groups.iter().map(|g| g.as_slice())),
        Ok(Retention {
            prior_pass: 5,
            new_pass: 6,
            rescued: 2,
            lost: 1,
            lost_to_unknown: 1,
            prior_confirmed: 4,
            new_confirmed: 4,
            added_confirmation: 3,
            lost_confirmation: 3,
            unresolved_to_pass: 1,
        })
    );
    let first = History {
        starts: &starts[..1],
        ..history
    };
    assert_eq!(
        first.compare([&groups[0][..]]),
        Ok(Retention {
            prior_pass: 1,
            prior_confirmed: 1,
            lost_to_unknown: 1,
            lost_confirmation: 1,
            ..Retention::default()
        })
    );
}

#[test]
fn reject_invalid_archives_or_a_single_reordered_missing_or_reused_trial() {
    let starts = [id("a"), id("b")];
    let versions = ["v0", "v1", "v2", "v3"].map(id);
    let h = History {
        plan: id("holdout"),
        starts: &starts,
        versions: &versions,
    };
    let [a, b] = starts.map(|start| trial_group(start, [(Unknown, Unknown); 4]));
    let groups = [&a[..], &b[..]];
    assert_eq!(h.compare(groups), Ok(Retention::default()));
    let reject = |bad: History<'_>| assert_eq!(bad.compare(groups), Err(Invalid));
    reject(History {
        plan: Id::default(),
        ..h
    });
    for axis in [
        &[][..],
        &[Id::default(), id("x")],
        &[id("x"); 2],
        &[id("y"), id("x")],
    ] {
        reject(History { starts: axis, ..h });
        reject(History {
            versions: axis,
            ..h
        });
    }
    let single = History {
        versions: &versions[..1],
        ..h
    };
    assert_eq!(single.compare([&a[..1], &b[..1]]), Err(Invalid));
    assert_eq!(h.compare([&a[..]]), Err(Matrix));
    assert_eq!(h.compare([&a[..], &b[..], &b[..]]), Err(Matrix));
    assert_eq!(h.compare([&b[..], &a[..]]), Err(Matrix));
    assert_eq!(h.compare([&a[..], &b[..3]]), Err(Matrix));
    let mut extra = b.to_vec();
    extra.push(b[3]);
    assert_eq!(h.compare([&a[..], &extra]), Err(Matrix));
    let mut reordered = b;
    reordered.swap(0, 1);
    assert_eq!(h.compare([&a[..], &reordered]), Err(Matrix));
    let changes: [fn(&mut ResultRow); 5] = [
        |r| r.plan = id("train"),
        |r| r.start = id("a"),
        |r| r.version = id("v0"),
        |r| r.run = Id::default(),
        |r| r.run = id("run0"),
    ];
    for change in changes {
        let mut group = b;
        change(&mut group[3]);
        assert_eq!(h.compare([&a[..], &group]), Err(Matrix));
    }
}
