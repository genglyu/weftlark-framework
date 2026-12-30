//! Verify the selected inputs against one question and one occupancy.
//! Do not infer a count from positive detections or a consumption receipt
//! from having the complete answer at the reader.
use super::{Ids, Table, collisions, id, proof, reserve, roles};
use crate::lock::{digest, fields, hex};
use crate::parse::{grade, time, token};
use crate::usage::hash;
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::Digest;
use weftlark::Grade::{self, Fail, Pass, Unknown};
use weftlark::usage::{Continuity, Coverage};

pub(super) struct Claims<'a> {
    unresolved: BTreeSet<&'a str>,
    observation: BTreeSet<&'a str>,
    count: BTreeSet<&'a str>,
}

impl<'a> Claims<'a> {
    /// Reserve inputs before independent counts, and counts before exits.
    /// Resolve collisions across all peers at once, regardless of name order.
    pub fn collect(
        answers: &'a Table,
        used: &mut Ids,
        origins: &impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
    ) -> Option<Self> {
        let mut unresolved = BTreeSet::new();
        let mut frames = Vec::new();
        let mut history = Vec::new();
        for answer in answers.values() {
            reserve(used, answer);
            used.insert(id(&answer["parts"]));
            used.insert(id(&answer["custody"]));
            for part in answer["parts"].as_object()?.values() {
                reserve(used, part);
                let raw = part["raw"].as_str()?;
                let roots = origins(&hash(&part["raw"])?).unwrap_or_default();
                if roots.is_empty() {
                    unresolved.insert(raw);
                }
                let mut keys: Ids = roots.iter().map(hex).collect();
                keys.insert(raw.to_owned());
                frames.push((raw, keys));
            }
            for segment in answer["custody"].as_array()? {
                reserve(used, segment);
                if let Some(key) = segment["proof"].as_str() {
                    history.push(key);
                }
            }
        }
        let all = frames
            .iter()
            .flat_map(|(_, keys)| keys.iter().map(String::as_str));
        let repeated = collisions(used, all.chain(history.iter().copied()));
        let mut observation: BTreeSet<_> = history
            .into_iter()
            .filter(|k| repeated.contains(k))
            .collect();
        for (raw, keys) in &frames {
            if keys.iter().any(|k| repeated.contains(k.as_str())) {
                observation.insert(*raw);
            }
        }
        let mut count = Vec::new();
        for answer in answers.values() {
            let witness = &answer["unique"];
            if !witness.is_null() {
                reserve(used, witness);
                if let Some(key) = witness["proof"].as_str() {
                    count.push(key);
                }
            }
        }
        Some(Self {
            unresolved,
            observation,
            count: collisions(used, count.into_iter()),
        })
    }

    pub fn evaluate(&self, q: &Value, ticket: &str, r: &Value) -> Option<(Grade, Grade)> {
        if !fields(
            r,
            &[
                "ticket",
                "parts",
                "ready_ns",
                "check_ns",
                "bound_ns",
                "checked_ns",
                "custody",
                "unique",
            ],
        ) || !digest(&r["ticket"])
        {
            return None;
        }
        let needs = q["needs"].as_object()?;
        let parts = r["parts"].as_object()?;
        let ready = time(&r["ready_ns"])?;
        let check = time(&r["check_ns"])?;
        let checked = time(&r["checked_ns"])?;
        let accepted = time(&q["accepted_ns"])?;
        let mut first = None::<u64>;
        let mut veto = r["ticket"] != ticket;
        let mut missing = parts.len() != needs.len()
            || ready > time(&q["ready_by_ns"])?
            || ready > check
            || check > checked;
        for (owner, part) in parts {
            let need = needs.get(owner)?;
            if !fields(
                part,
                &[
                    "ticket",
                    "source",
                    "raw",
                    "support",
                    "state",
                    "lower_ns",
                    "upper_ns",
                    "arrived_ns",
                ],
            ) || !digest(&part["ticket"])
                || !digest(&part["raw"])
                || !token(&part["source"])
            {
                return None;
            }
            let lower = time(&part["lower_ns"])?;
            let upper = time(&part["upper_ns"])?;
            let arrived = time(&part["arrived_ns"])?;
            let state = grade(&part["state"])?;
            let support = roles(&part["support"])?;
            first = Some(first.map_or(lower, |t| t.min(lower)));
            veto |= part["ticket"] != ticket
                || part["source"] != need["source"]
                || self.observation.contains(part["raw"].as_str()?)
                || state == Fail;
            missing |= state != Pass
                || self.unresolved.contains(part["raw"].as_str()?)
                || !roles(&need["roles"])?.is_subset(&support)
                || !(accepted <= lower && lower <= upper && upper <= arrived && arrived <= ready);
        }

        if r["bound_ns"].is_null() {
            missing = true;
        } else {
            // Profile timestamps/durations are capped at i64::MAX.
            let latest = check + time(&r["bound_ns"])?;
            let ttl = time(&q["ttl_ns"])?;
            missing |= checked > latest
                || latest >= time(&q["until_ns"])?
                || first.is_none_or(|start| latest >= start + ttl);
        }

        // Validate even when a required part is missing. An explicit loss
        // or contradiction stays visible alongside incomplete evidence.
        let history = self.custody(q, ticket, &r["custody"], first, checked)?;
        let seen = if veto || history == Fail {
            Fail
        } else if missing || history != Pass {
            Unknown
        } else {
            Pass
        };
        let unique = self.count(q, ticket, &r["unique"], checked, seen)?;
        Some((seen, unique))
    }

    fn custody(
        &self,
        q: &Value,
        ticket: &str,
        list: &Value,
        first: Option<u64>,
        checked: u64,
    ) -> Option<Grade> {
        let seal = hash(&q["occupancy"])?;
        let mut continuity = first.and_then(|start| Continuity::new(seal, start));
        let mut last_from = None;
        let mut last_end = None;
        let mut loss = false;
        let mut missing = false;
        for record in list.as_array()? {
            if !fields(
                record,
                &[
                    "ticket",
                    "occupancy",
                    "source",
                    "from_ns",
                    "through_ns",
                    "state",
                    "proof",
                ],
            ) || !witness_fields(record)
            {
                return None;
            }
            let from_ns = time(&record["from_ns"])?;
            let through_ns = time(&record["through_ns"])?;
            let intact = grade(&record["state"])?;
            let reference = record["proof"].as_str();
            loss |= intact == Fail
                || record["source"] != q["keeper"]
                || record["ticket"] != ticket
                || record["occupancy"] != q["occupancy"]
                || reference.is_some_and(|p| self.observation.contains(p));
            let span = Coverage {
                seal,
                from_ns,
                through_ns,
                intact,
            };
            missing |= reference.is_none()
                || last_from.is_some_and(|t| t > from_ns)
                || continuity
                    .as_mut()
                    .is_none_or(|c| c.check(through_ns, Some(span)) != Pass);
            last_from = Some(from_ns);
            last_end = Some(through_ns);
        }
        Some(if loss {
            Fail
        } else if missing || last_end != Some(checked) {
            Unknown
        } else {
            Pass
        })
    }

    fn count(
        &self,
        q: &Value,
        ticket: &str,
        w: &Value,
        checked: u64,
        seen: Grade,
    ) -> Option<Grade> {
        if w.is_null() {
            return Some(Unknown);
        }
        if !fields(
            w,
            &["ticket", "source", "occupancy", "at_ns", "state", "proof"],
        ) || !witness_fields(w)
        {
            return None;
        }
        let state = grade(&w["state"])?;
        let at = time(&w["at_ns"])?;
        let evidence = w["proof"].as_str();
        Some(
            if state == Fail
                || w["ticket"] != ticket
                || w["source"] != q["verifier"]
                || w["occupancy"] != q["occupancy"]
                || evidence.is_some_and(|p| self.count.contains(p))
            {
                Fail
            } else if seen == Pass && state == Pass && at == checked && evidence.is_some() {
                Pass
            } else {
                Unknown
            },
        )
    }
}

fn witness_fields(v: &Value) -> bool {
    digest(&v["ticket"]) && digest(&v["occupancy"]) && token(&v["source"]) && proof(&v["proof"])
}
