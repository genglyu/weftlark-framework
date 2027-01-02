//! Sensor View 1. One receiver contract, then one synchronous frame per line.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark::sensor_view::{Binding, Channel, Frame, Origin, Plan, Reading, View};
use weftlark_wire::{
    Names,
    parse::{parse, time},
};

fn exact(v: &Value, keys: &[&str]) -> Option<()> {
    let obj = v.as_object()?;
    (obj.len() == keys.len() && keys.iter().all(|k| obj.contains_key(*k))).then_some(())
}

fn binding(v: &Value, names: &mut Names) -> Option<Binding> {
    Some(Binding {
        run: names.intern(v["run"].as_str()?).ok()?,
        view: names.intern(v["view"].as_str()?).ok()?,
        epoch: names.intern(v["epoch"].as_str()?).ok()?,
        clock: names.intern(v["clock"].as_str()?).ok()?,
    })
}

fn install<'a>(
    line: &mut [u8],
    names: &mut Names,
    channels: &'a mut Vec<Channel>,
) -> Option<View<'a>> {
    let v = parse(line)?;
    exact(
        &v,
        &[
            "run",
            "view",
            "epoch",
            "clock",
            "period_ns",
            "ttl_ns",
            "channels",
        ],
    )?;
    for c in v["channels"].as_array()? {
        exact(c, &["name", "min", "max", "required"])?;
        channels.push(Channel {
            name: names.intern(c["name"].as_str()?).ok()?,
            min: c["min"].as_i64()?.try_into().ok()?,
            max: c["max"].as_i64()?.try_into().ok()?,
            required: c["required"].as_bool()?,
        });
    }
    View::open(Plan {
        binding: binding(&v, names)?,
        period_ns: time(&v["period_ns"])?,
        ttl_ns: time(&v["ttl_ns"])?,
        channels,
    })
    .ok()
}

fn project(line: &mut [u8], names: &mut Names, view: &mut View<'_>) -> Option<Value> {
    let v = parse(line)?;
    exact(&v, &["now_ns", "frame"])?;
    let f = &v["frame"];
    exact(
        f,
        &[
            "run",
            "view",
            "epoch",
            "clock",
            "source",
            "seq",
            "sampled_ns",
            "values",
        ],
    )?;
    if f["source"].as_str()? != "measurement" {
        return None;
    }
    let mut values = Vec::new();
    for item in f["values"].as_array()? {
        exact(item, &["name", "value"])?;
        values.push(Reading {
            name: names.intern(item["name"].as_str()?).ok()?,
            value: if item["value"].is_null() {
                None
            } else {
                Some(item["value"].as_i64()?.try_into().ok()?)
            },
        });
    }
    let sample = view
        .accept(
            time(&v["now_ns"])?,
            Frame {
                binding: binding(f, names)?,
                origin: Origin::Measurement,
                seq: f["seq"].as_u64()?.try_into().ok()?,
                sampled_ns: time(&f["sampled_ns"])?,
                values: &values,
            },
        )
        .ok()?;
    Some(json!({
        "seq": sample.seq, "sampled_ns": sample.sampled_ns.to_string(),
        "values": sample.values().collect::<Vec<_>>()
    }))
}

fn main() -> io::Result<()> {
    let mut lines = io::stdin().lock().split(b'\n');
    let mut out = io::stdout().lock();
    let Some(first) = lines.next() else {
        return Ok(());
    };
    let mut names = Names::default();
    let mut channels = Vec::new();
    let mut stream = install(&mut first?, &mut names, &mut channels);
    let error = stream.is_none().then_some("invalid_view");
    writeln!(out, "{}", json!({"error":error, "sample":null}))?;
    out.flush()?;
    for line in lines {
        let mut line = line?;
        let (error, sample) = match stream.as_mut() {
            None => (Some("closed"), Value::Null),
            Some(view) => match project(&mut line, &mut names, view) {
                Some(value) => (None, value),
                None => {
                    stream = None;
                    (Some("invalid_frame"), Value::Null)
                }
            },
        };
        writeln!(out, "{}", json!({"error":error, "sample":sample}))?;
        out.flush()?;
    }
    Ok(())
}
