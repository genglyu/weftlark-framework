//! Only the Rust installation and local evidence APIs. No trusted device or clock.
use serde_json::{Value, json};
use weftlark::routine::{Decision, Event, Run};
use weftlark::{Buffer, Dynamic, Error, Id, Key, Observe, Profile, Stamp};
use weftlark_wire::{
    Names,
    decode::{Packet, decode},
    lock::{hex, manifest_id},
    routine::{Acquisition, Library, review, review_with_originals},
};

fn sample() -> Value {
    serde_json::from_str(include_str!(
        "../../../protocol/examples/decisions/routine-example.json"
    ))
    .unwrap()
}

fn hardware() -> Value {
    json!({
        "v":"0.2", "op":"configure","resource":"hand","profile":"demo","clock":"mono",
        "frame":"palm","context":"jig","epoch":1,"floor":6,
        "skill":"pick","revision":"r1","mode":"position","criterion":"whole",
        "tick_ns":"1000000","ttl_ns":"5000000",
        "inputs":[{"name":"present","unit":"bool"},{"name":"force","unit":"mN"},{"name":"aligned","unit":"bool"}],
        "axes":[
            {"name":"close","unit":"mrad","min":0,"max":45,"max_step":10,"initial":0},
            {"name":"height","unit":"mm","min":0,"max":30,"max_step":25,"initial":0}
        ]
    })
}

fn profile(v: &Value, names: &mut Names) -> Profile<Dynamic> {
    let Packet::Configure(p) = decode(v, names).unwrap() else {
        panic!()
    };
    assert!(p.valid());
    *p
}

fn run() -> Run<Dynamic> {
    let id = |n: &str| Id::new(n).unwrap();
    Run {
        id: id("dry.1"),
        writer: id("drive"),
        key: Key {
            resource: id("hand"),
            task: id("pick"),
            generation: 7,
        },
        clock: id("mono"),
        context: id("jig"),
        starts_ns: 0,
        deadline_ns: 50_000_000,
        initial: vec![0, 0].into(),
    }
}

fn load(program: &Value, names: &mut Names) -> Library {
    Library::load(
        &mut serde_json::to_vec_pretty(program).unwrap(),
        &manifest_id(program),
        names,
    )
    .unwrap()
}

#[test]
fn a_wrong_pin_cannot_install_long_names_in_the_host_symbol_table() {
    let mut data = sample()["program"].take();
    let expected = manifest_id(&data);
    let mut names = Names::default();
    let long = "axis.".repeat(30);
    data["axes"][0]["name"] = json!(long);
    let mut raw = serde_json::to_vec(&data).unwrap();
    assert!(Library::load(&mut raw, &expected, &mut names).is_none());
    assert_eq!(names.resolve(&Id::handle(0)), None);
    let lib = load(&data, &mut names);
    let table = lib.table();
    let mut config = hardware();
    config["axes"][0]["name"] = json!(long);
    let p = profile(&config, &mut names);
    assert!(table.start(&p, run(), &mut []).is_ok());
    config["axes"][0]["name"] = json!(format!("{long}x"));
    let other = profile(&config, &mut names);
    assert_eq!(
        table.start(&other, run(), &mut []).err(),
        Some(Error::WrongBinding)
    );
}

#[test]
fn the_same_library_checks_every_new_binding_against_the_actual_profile() {
    let mut names = Names::default();
    let lib = load(&sample()["program"], &mut names);
    let table = lib.table();
    for fault in 0..10 {
        let mut config = hardware();
        match fault {
            0 => config["inputs"].as_array_mut().unwrap().swap(0, 2),
            1 => config["axes"].as_array_mut().unwrap().swap(0, 1),
            2 => config["inputs"][1]["unit"] = json!("N"),
            3 => config["axes"][1]["unit"] = json!("m"),
            4 => config["tick_ns"] = json!("999999"),
            5 => config["ttl_ns"] = json!("5000001"),
            6 => config["resource"] = json!("other"),
            7 => config["clock"] = json!("remote"),
            8 => config["context"] = json!("table"),
            _ => config["floor"] = json!(7),
        }
        let p = profile(&config, &mut names);
        assert_eq!(
            table.start(&p, run(), &mut []).err(),
            Some(Error::WrongBinding),
            "{fault}"
        );
    }
    let p = profile(&hardware(), &mut names);
    for initial in [[-1, 0], [46, 0], [0, 31]] {
        let r = Run {
            initial: initial.to_vec().into(),
            ..run()
        };
        assert_eq!(table.start(&p, r, &mut []).err(), Some(Error::WrongBinding));
    }
    let short = Run {
        initial: vec![0].into(),
        ..run()
    };
    assert_eq!(
        table.start(&p, short, &mut []).err(),
        Some(Error::AxisCount)
    );
    let alias = Run {
        writer: Id::new("object.camera").unwrap(),
        ..run()
    };
    assert_eq!(
        table.start(&p, alias, &mut []).err(),
        Some(Error::InvalidProfile)
    );
    // Cold-start zeroes must not overwrite a later physical command reference.
    let r = Run {
        initial: vec![45, 30].into(),
        ..run()
    };
    let mut m = table.start(&p, r, &mut []).unwrap();
    let frame = Observe {
        sample: 1,
        stamp: Stamp {
            clock: p.clock,
            context: p.context,
            sampled_ns: 10,
            error_ns: 0,
        },
        clear: true,
        values: vec![1, 0, 1].into(),
    };
    let Decision::Call { proposal, .. } = m.advance(10, Event::Sense(&frame)).decision else {
        panic!()
    };
    assert_eq!(proposal.values.as_slice(), [40, 30]);
}

// This frozen fixture stands in for an authenticated measurement catalogue.
fn recorded(archive: &Value, a: &Acquisition<'_>) -> bool {
    a.run == &archive["run"]
        && archive["events"]
            .as_array()
            .unwrap()
            .windows(2)
            .any(|pair| {
                let (write, effect) = (&pair[0], &pair[1]);
                write["op"] == "written"
                    && manifest_id(write) == a.write
                    && effect["criterion"] == a.criterion
                    && effect["readings"].as_array().unwrap().contains(&json!({
                        "proof":hex(&a.proof),"sampled_ns":a.sampled_ns.to_string(),
                        "source":a.source, "unit":a.unit, "value":a.value
                    }))
            })
}

#[test]
fn losing_one_original_keeps_the_call_and_write_but_blocks_the_effect() {
    let archive = sample();
    let known = |report: &Acquisition<'_>| recorded(&archive, report);
    let baseline = review(&archive).unwrap();
    assert_eq!(baseline["state"], "finish");
    assert_eq!(
        review_with_originals(&archive, known),
        Some(baseline.clone())
    );
    for i in [2, 5, 8] {
        for original in archive["events"][i]["readings"].as_array().unwrap() {
            let denied =
                review_with_originals(&archive, |a| known(a) && hex(&a.proof) != original["proof"])
                    .unwrap();
            let log = denied["log"].as_array().unwrap();
            assert_eq!(denied["state"], "ask");
            assert_eq!(log[..i], baseline["log"].as_array().unwrap()[..i]);
            assert_eq!(log[i], json!({"op":"ask","reason":"mismatch"}));
            assert!(log[i + 1..].iter().all(|s| s == &json!({"op":"ignored"})));
        }
    }
    let mut altered = archive.clone();
    altered["events"][8]["readings"][1]["value"] = json!(52);
    assert_eq!(review(&altered).unwrap(), baseline);
    let result = review_with_originals(&altered, known).unwrap();
    assert_eq!(result["log"][8], json!({"op":"ask","reason":"mismatch"}));
}
