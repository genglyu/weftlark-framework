//! Exercise the host API and build clicks from the published A2UI frames.
use serde_json::{Value, json};
use std::{cell::RefCell, rc::Rc};
use weftlark_view::{BASIC, Board, Error, Intent, Offer, Panel, Plugin};

struct Pane {
    name: &'static str,
    needs: &'static [&'static str],
    dropped: Rc<RefCell<Vec<&'static str>>>,
}

impl Plugin<u32> for Pane {
    fn id(&self) -> &'static str {
        self.name
    }
    fn requires(&self) -> &'static [&'static str] {
        self.needs
    }
    fn render(&self, remaining: &u32) -> Panel {
        Panel {
            title: self.name.into(),
            lines: vec![format!("{remaining} left")],
            buttons: vec![
                ("look", "Look".into()),
                ("wait", "Wait".into()),
                ("clear", "Clear".into()),
            ],
        }
    }
}

impl Drop for Pane {
    fn drop(&mut self) {
        self.dropped.borrow_mut().push(self.name);
    }
}

fn pane(name: &'static str) -> Pane {
    Pane {
        name,
        needs: &[],
        dropped: Rc::default(),
    }
}

fn offer() -> Offer {
    Offer {
        actor: "reviewer".into(),
        branch: "west".into(),
        point: "p1".into(),
        since: 10,
        until: 20,
        choices: vec!["look".into(), "wait".into()],
    }
}

fn board() -> Board<u32> {
    let mut board = Board::new("desk.r1").unwrap();
    board.mount(pane("lens")).unwrap();
    board
}

fn buttons(frames: &[Value]) -> impl Iterator<Item = &Value> {
    frames.last().unwrap()["updateComponents"]["components"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|c| c["component"] == "Button")
}

fn click(frames: &[Value], index: usize) -> Value {
    let button = buttons(frames).nth(index).unwrap();
    let event = &button["action"]["event"];
    json!({"version":"v0.9", "action":{
        "surfaceId": frames.last().unwrap()["updateComponents"]["surfaceId"],
        "sourceComponentId":button["id"], "name":event["name"], "context":event["context"],
        "timestamp":"2000-02-29T23:59:59.999Z"
    }})
}

fn publish(board: &mut Board<u32>) -> Value {
    click(&board.publish(&2, Some(offer())).unwrap(), 0)
}

fn submit(board: &mut Board<u32>, packet: &Value) -> Result<Intent, Error> {
    board.submit(
        packet.to_string().as_bytes(),
        "reviewer",
        10,
        Some(&offer()),
    )
}

#[test]
fn dependents_release_before_providers_on_detach_and_drop() {
    let dropped = Rc::new(RefCell::new(Vec::new()));
    let plugin = |name, needs| Pane {
        name,
        needs,
        dropped: dropped.clone(),
    };
    let mut b = Board::new("demo").unwrap();
    b.mount(plugin("base", &[])).unwrap();
    b.mount(plugin("other", &[])).unwrap();
    b.mount(plugin("detail", &["base", "other"])).unwrap();
    b.mount(plugin("lens", &["detail"])).unwrap();
    b.mount(plugin("meter", &["other"])).unwrap();
    let old = publish(&mut b);
    let order = b.unmount("base");
    assert_eq!(order, ["lens", "detail", "base"]);
    assert_eq!(*dropped.borrow(), order);
    assert_eq!(submit(&mut b, &old), Err(Error::Inactive));
    let fresh = publish(&mut b);
    assert_eq!(submit(&mut b, &fresh).unwrap().plugin, "other");
    drop(b);
    assert_eq!(
        *dropped.borrow(),
        ["lens", "detail", "base", "meter", "other"]
    );
}

#[test]
fn only_a_successful_mount_changes_the_live_menu() {
    assert!(Board::<u32>::new("bad stream").is_none());
    let mut b = board();
    let old = publish(&mut b);
    assert_eq!(b.mount(pane("lens")), Err(Error::Plugin));
    assert_eq!(b.mount(pane("")), Err(Error::Plugin));
    let mut detail = pane("detail");
    detail.needs = &["lens", "missing"];
    assert_eq!(b.mount(detail), Err(Error::Dependency));
    assert!(b.unmount("missing").is_empty());
    assert_eq!(submit(&mut b, &old).unwrap().plugin, "lens");
    let old = publish(&mut b);
    b.mount(pane("meter")).unwrap();
    assert_eq!(submit(&mut b, &old), Err(Error::Inactive));
}

#[test]
fn inspect_only_publishes_the_read_model_and_closes_the_previous_menu() {
    let mut b = board();
    let old = publish(&mut b);
    let frames = b.publish(&3, None).unwrap();
    assert_eq!(frames.len(), 4);
    assert!(frames.iter().all(|f| f["version"] == "v0.9"));
    assert_eq!(
        frames[0]["deleteSurface"]["surfaceId"],
        old["action"]["surfaceId"]
    );
    let created = &frames[1]["createSurface"];
    assert_eq!(created["catalogId"], BASIC);
    let surface = &created["surfaceId"];
    assert_ne!(surface, &old["action"]["surfaceId"]);
    let data = &frames[2]["updateDataModel"];
    assert_eq!(data["surfaceId"], *surface);
    let view = &frames[3]["updateComponents"];
    assert_eq!(view["surfaceId"], *surface);
    let lines: Vec<_> = view["components"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|c| c["component"] == "Text")
        .map(|c| {
            data["value"]
                .pointer(c["text"]["path"].as_str().unwrap())
                .unwrap()
        })
        .collect();
    assert_eq!(lines, ["lens", "3 left"]);
    assert_eq!(buttons(&frames).count(), 0);
    assert_eq!(submit(&mut b, &old), Err(Error::Inactive));
    assert_eq!(b.unmount("lens"), ["lens"]);
    assert_eq!(
        b.publish(&3, Some(offer())).unwrap(),
        [json!({"version":"v0.9","deleteSurface":{"surfaceId":surface}})]
    );
    assert!(b.close().is_empty());
}

#[test]
fn one_click_yields_only_an_intent_and_consumes_all_siblings() {
    let mut b = board();
    b.mount(pane("meter")).unwrap();
    let frames = b.publish(&2, Some(offer())).unwrap();
    let choices: Vec<_> = buttons(&frames)
        .map(|c| &c["action"]["event"]["name"])
        .collect();
    assert_eq!(choices, ["look", "wait", "look", "wait"]);
    let packet = click(&frames, 3);
    let raw = packet.to_string();
    assert_eq!(
        b.submit(raw.as_bytes(), "other", 10, Some(&offer())),
        Err(Error::Actor)
    );
    let intent = submit(&mut b, &packet).unwrap();
    assert_eq!(
        intent,
        Intent {
            actor: "reviewer".into(),
            branch: "west".into(),
            point: "p1".into(),
            surface: frames[0]["createSurface"]["surfaceId"]
                .as_str()
                .unwrap()
                .into(),
            plugin: "meter",
            choice: "wait".into(),
            received: 10,
        }
    );
    for i in 0..4 {
        assert_eq!(submit(&mut b, &click(&frames, i)), Err(Error::Inactive));
    }
}

#[test]
fn replacement_revoke_and_close_retire_old_buttons_even_for_identical_offers() {
    let mut b = board();
    let first = publish(&mut b);
    let second = publish(&mut b);
    assert_eq!(submit(&mut b, &first), Err(Error::Stale));
    assert_eq!(submit(&mut b, &second).unwrap().choice, "look");
    let third = publish(&mut b);
    b.revoke();
    assert_eq!(submit(&mut b, &third), Err(Error::Inactive));
    let fourth = publish(&mut b);
    assert_eq!(
        b.close()[0]["deleteSurface"]["surfaceId"],
        fourth["action"]["surfaceId"]
    );
    assert_eq!(submit(&mut b, &fourth), Err(Error::Inactive));
    let fifth = publish(&mut b);
    for stale in [&first, &second, &third, &fourth] {
        assert_eq!(submit(&mut b, stale), Err(Error::Stale));
    }
    assert!(submit(&mut b, &fifth).is_ok());
}

#[test]
fn clicks_stay_with_their_stream_and_mount_instance() {
    let mut first = board();
    let mut restarted = Board::new("desk.r2").unwrap();
    restarted.mount(pane("lens")).unwrap();
    let left = publish(&mut first);
    let right = publish(&mut restarted);
    assert_eq!(submit(&mut first, &right), Err(Error::Stale));
    assert_eq!(submit(&mut restarted, &left), Err(Error::Stale));
    assert!(submit(&mut first, &left).is_ok());
    assert_eq!(restarted.unmount("lens"), ["lens"]);
    restarted.mount(pane("lens")).unwrap();
    let fresh = publish(&mut restarted);
    assert_eq!(submit(&mut restarted, &right), Err(Error::Stale));
    assert_eq!(submit(&mut restarted, &fresh).unwrap().plugin, "lens");
}

#[test]
fn changed_or_withdrawn_host_offer_cannot_be_restored_by_retry() {
    let mut b = board();
    for current in [
        None,
        Some(Offer {
            actor: "other".into(),
            ..offer()
        }),
        Some(Offer {
            branch: "east".into(),
            ..offer()
        }),
        Some(Offer {
            point: "p2".into(),
            ..offer()
        }),
        Some(Offer {
            since: 9,
            ..offer()
        }),
        Some(Offer {
            until: 21,
            ..offer()
        }),
        Some(Offer {
            choices: vec!["look".into()],
            ..offer()
        }),
    ] {
        let packet = publish(&mut b);
        let raw = packet.to_string();
        assert_eq!(
            b.submit(raw.as_bytes(), "reviewer", 10, current.as_ref()),
            Err(Error::Stale)
        );
        assert_eq!(submit(&mut b, &packet), Err(Error::Inactive));
    }
}

#[test]
fn invalid_publish_revokes_the_last_menu() {
    let mut b = board();
    for invalid in [
        Offer {
            actor: "".into(),
            ..offer()
        },
        Offer {
            branch: "a/b".into(),
            ..offer()
        },
        Offer {
            point: "p 2".into(),
            ..offer()
        },
        Offer {
            since: 20,
            ..offer()
        },
        Offer {
            choices: vec![],
            ..offer()
        },
        Offer {
            choices: vec!["look".into(), "look".into()],
            ..offer()
        },
        Offer {
            choices: vec!["bad name".into()],
            ..offer()
        },
    ] {
        let old = publish(&mut b);
        assert_eq!(b.publish(&2, Some(invalid)), Err(Error::Offer));
        assert_eq!(submit(&mut b, &old), Err(Error::Inactive));
    }
}

#[test]
fn receiver_time_seals_the_window_even_if_the_expired_packet_is_malformed() {
    let mut b = board();
    for now in [9, 20, u64::MAX] {
        let packet = publish(&mut b);
        let raw = packet.to_string();
        let input = if now == u64::MAX { "{" } else { &raw };
        assert_eq!(
            b.submit(input.as_bytes(), "reviewer", now, Some(&offer())),
            Err(Error::Window)
        );
        assert_eq!(submit(&mut b, &packet), Err(Error::Inactive));
    }
    let mut packet = publish(&mut b);
    packet["action"]["timestamp"] = json!("2099-12-31T00:00:00Z");
    let raw = packet.to_string();
    let receipt = b
        .submit(raw.as_bytes(), "reviewer", 19, Some(&offer()))
        .unwrap();
    assert_eq!(receipt.received, 19);
}

#[test]
fn wrong_context_source_choice_or_shape_cannot_consume_the_real_click() {
    let mut b = board();
    let good = publish(&mut b);
    for (path, value, error) in [
        ("/version", "v0.8", Error::Message),
        ("/action/context/branch", "east", Error::Stale),
        ("/action/context/point", "p2", Error::Stale),
        ("/action/sourceComponentId", "root", Error::Choice),
        ("/action/name", "wait", Error::Choice),
        ("/action/name", "clear", Error::Choice),
        ("/action/timestamp", "1900-02-29T00:00:00Z", Error::Message),
        ("/action/timestamp", "2000-04-31T00:00:00Z", Error::Message),
        ("/action/timestamp", "2000-01-01T24:00:00Z", Error::Message),
        (
            "/action/timestamp",
            "2000-01-01T01:02:03.00Z",
            Error::Message,
        ),
    ] {
        let mut bad = good.clone();
        *bad.pointer_mut(path).unwrap() = json!(value);
        assert_eq!(submit(&mut b, &bad), Err(error), "{path} = {value}");
    }
    let mut extra = good.clone();
    extra["action"]["actor"] = json!("reviewer");
    assert_eq!(submit(&mut b, &extra), Err(Error::Message));
    let duplicate = good
        .to_string()
        .replace(r#""point":"p1""#, r#""point":"p1","point":"p1""#);
    assert_eq!(
        b.submit(duplicate.as_bytes(), "reviewer", 10, Some(&offer())),
        Err(Error::Message)
    );
    assert_eq!(submit(&mut b, &good).unwrap().choice, "look");
}
