//! An offline continuity check over complete consecutive batches.
use super::{Ids, Table, batch};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;

#[derive(Default)]
struct Member {
    requests: usize,
    started: usize,
    seen: usize,
    unique: usize,
    missed: usize,
    partial: usize,
    max_wait: Option<u64>,
    max_unserved_slots: Option<usize>,
    last_missed: Option<usize>,
    streak: usize,
    max_miss_run: usize,
}

impl Member {
    fn observe(&mut self, r: &Value, window: usize) -> bool {
        self.requests += 1;
        self.seen += usize::from(r["seen"] == "pass");
        self.unique += usize::from(r["unique"] == "pass");
        if let Some(s) = r["slot"].as_u64() {
            self.started += 1;
            self.max_wait = self.max_wait.max(Some(s - 1));
            true
        } else {
            self.missed += 1;
            self.max_unserved_slots = self.max_unserved_slots.max(Some(window));
            false
        }
    }

    fn missed_batch(&mut self, n: usize) {
        self.streak = if self.last_missed.is_some_and(|last| last + 1 == n) {
            self.streak + 1
        } else {
            1
        };
        self.last_missed = Some(n);
        self.max_miss_run = self.max_miss_run.max(self.streak);
    }

    fn report(self) -> Value {
        json!({
            "requests":self.requests,"started":self.started,"seen":self.seen,"unique":self.unique,
            "missed":self.missed,"max_wait":self.max_wait,"max_miss_run":self.max_miss_run,
            "partial":self.partial,"max_unserved_slots":self.max_unserved_slots
        })
    }
}

/// Review a nonempty array of consecutive batches, retaining the previous
/// claims and the identities of submitted evidence. Each member has one
/// opportunity per batch where it made at least one request. An absent
/// member breaks a consecutive miss run. Waiting counts logical slots.
pub fn review_series(data: &Value) -> Option<Value> {
    review_series_with_origins(data, |key| Some(BTreeSet::from([*key])))
}

/// Like [`review_series`], with the same trusted acquisition index as
/// [`super::review_with_origins`] for every batch in this sequence.
pub fn review_series_with_origins(
    data: &Value,
    origins: impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
) -> Option<Value> {
    let items = data.as_array()?;
    let domain = &items.first()?["plan"];
    let first = domain["batch"].as_u64()?;
    let mut held = domain["held"].clone();
    let mut used = Ids::new();
    let mut totals = BTreeMap::<&str, Member>::new();
    for (index, item) in items.iter().enumerate() {
        let plan = &item["plan"];
        if ["world", "run", "clock", "clock_epoch"]
            .iter()
            .any(|k| plan[*k] != domain[*k])
            || plan["batch"].as_u64()? != first.checked_add(index as u64)?
            || plan["held"] != held
        {
            return None;
        }
        let report = batch(item, &mut used, &origins)?;
        let slots = report["slots"].as_array()?;
        held = slots.last()?["held"].clone();
        let mut attempts = BTreeMap::<&str, bool>::new();
        for (question, request) in plan["questions"].as_object()? {
            let member = request["member"].as_str()?;
            let totals = totals.entry(member).or_default();
            *attempts.entry(member).or_default() |=
                totals.observe(&report["questions"][question], slots.len());
        }
        // Charge a tentative vote to the requester, not the sender. A
        // later success does not erase a wasted port in an earlier slot.
        for slot in slots {
            for port in slot["partial"].as_array()? {
                let question = slot["votes"][port.as_str()?].as_str()?;
                let member = plan["questions"][question]["member"].as_str()?;
                totals.get_mut(member)?.partial += 1;
            }
        }
        for (member, started) in attempts {
            if !started {
                totals.get_mut(member)?.missed_batch(index);
            }
        }
    }
    let members: Table = totals
        .into_iter()
        .map(|(key, stats)| (key.to_owned(), stats.report()))
        .collect();
    Some(json!({"error":null,"batches":items.len(),"held":held,"members":members}))
}
