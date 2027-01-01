//! Run the language-neutral Component 1 traces against the public host API.
use serde_json::Value;
use std::collections::BTreeMap;
use weftlark_component::{Call, Cleanup, Error, Host, Instance, Outcome, Phase};

#[derive(Default)]
struct Trace<'a> {
    host: Host<&'a str>,
    // Keep the original identities even after completion and name reuse.
    instances: BTreeMap<&'a str, Instance>,
    calls: BTreeMap<&'a str, Call>,
    cleanups: BTreeMap<&'a str, Cleanup>,
}

fn text(value: &Value) -> &str {
    value.as_str().unwrap()
}

impl<'a> Trace<'a> {
    fn step(&mut self, input: &'a [Value]) -> Result<&'a str, Error> {
        let key = text(&input[1]);
        match (text(&input[0]), &input[2..]) {
            ("install", [name, deps]) => {
                let deps: Vec<_> = deps.as_array().unwrap().iter().map(text).collect();
                let id = self.host.install(text(name), &deps, key)?;
                assert!(self.instances.insert(key, id).is_none());
            }
            ("start", [pins]) => {
                let pins: Vec<_> = pins
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|pin| self.instances[text(pin)].clone())
                    .collect();
                self.host.start(&self.instances[key], &pins)?;
            }
            ("started", [ok]) => {
                self.host
                    .started(&self.instances[key], ok.as_bool().unwrap())?;
            }
            ("retire", []) => {
                self.host.retire(&self.instances[key])?;
            }
            ("phase", []) => {
                return Ok(match self.host.phase(&self.instances[key])? {
                    Phase::Waiting => "waiting",
                    Phase::Starting => "starting",
                    Phase::Ready => "ready",
                    Phase::Draining => "draining",
                    Phase::Cleaning => "cleaning",
                    Phase::Failed => "failed",
                });
            }
            ("lookup", []) => {
                let Some(id) = self.host.lookup(key) else {
                    return Ok("none");
                };
                let alias = self
                    .instances
                    .iter()
                    .find_map(|(&alias, known)| (known == &id).then_some(alias))
                    .expect("lookup returned an unregistered instance");
                return Ok(alias);
            }
            ("begin", [alias]) => {
                let ticket = self.host.begin(&self.instances[key])?;
                assert!(self.calls.insert(text(alias), ticket).is_none());
            }
            ("access", []) => {
                return self
                    .host
                    .access(self.calls.get(key).ok_or(Error::Stale)?)
                    .copied();
            }
            ("finish", []) => self.host.finish(self.calls.get(key).ok_or(Error::Stale)?)?,
            ("cleanup", [alias]) => {
                let ticket = self.host.begin_cleanup(&self.instances[key])?;
                assert!(self.cleanups.insert(text(alias), ticket).is_none());
            }
            ("cleaned", [result]) => {
                let outcome = match text(result) {
                    "done" => Outcome::Done,
                    "failed" => Outcome::Failed,
                    "unknown" => Outcome::Unknown,
                    _ => panic!("unknown outcome {result}"),
                };
                self.host
                    .cleaned(self.cleanups.get(key).ok_or(Error::Stale)?, outcome)?;
            }
            _ => panic!("unknown operation {input:?}"),
        }
        Ok("ok")
    }
}

#[test]
fn component_traces() {
    let data: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/component-v1-cases.json"
    ))
    .unwrap();
    assert_eq!(data["component"], "1");
    let cases = data["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let id = text(&case["id"]);
        let mut trace = Trace::default();
        let steps = case["steps"].as_array().unwrap();
        assert!(!steps.is_empty(), "{id}");
        for (i, row) in steps.iter().enumerate() {
            let (expected, input) = row.as_array().unwrap().split_last().unwrap();
            let actual = trace.step(input).unwrap_or("reject");
            assert_eq!(actual, text(expected), "{id} step {} {row}", i + 1);
        }
    }
}
