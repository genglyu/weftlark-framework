"""Offline synthetic receiver boundary checks. No author policy is imported."""
import copy
import hashlib
import json
import subprocess
import sys


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def fixture():
    contract = dict(recovery="1", mission="a" * 64, start_ns="0",
                    deadline_ns="100000000", limit=2)
    task = digest(contract)
    assessment = dict(op="assess", task=task, run=task, attempt=1,
                      at_ns="100", sample_ns="90", proof="b" * 64,
                      actual="pass", effect="fail", goal="fail", history="pass", exit="pass")
    reading = dict(method="3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718",
                   stable=True, permit=True, budget=19, at_ns="4001100", first_ns="1000",
                   empty=True, identity=True, move=True, contact=True, drop=True,
                   confidence_pct=98, x=100, offset=2, station=180, limit=18,
                   mu_low=70, stiffness=1000)
    return dict(contract=contract, assessment=assessment, reading=reading)


def main(binary):
    cases = []
    def add(name, changes, expected, assessment=None):
        p = fixture()
        p["reading"].update(changes)
        if assessment:
            p["assessment"].update(assessment)
        cases.append((name, p, expected))

    add("valid", {}, ("prepare", "selected"))
    add("wrong clock", {"at_ns": "4001101"}, None)
    add("reversed clock", {"at_ns": "999"}, None)
    add("old snapshot", {"first_ns": "99", "at_ns": "4000199"}, ("observe", "snapshot"))
    add("unknown execution", {}, ("observe", "execution"), {"actual": "unknown"})
    add("unknown goal", {}, ("observe", "goal"), {"goal": "unknown"})
    add("unknown history", {}, ("observe", "history"), {"history": "unknown"})
    add("budget", {"budget": 18}, ("hold", "authority"))
    add("revoked", {"permit": False}, ("hold", "authority"))
    add("movement revoked", {"move": False}, ("hold", "authority"))
    add("contact revoked", {"contact": False}, ("hold", "authority"))
    add("drop forbidden", {"drop": False}, ("hold", "authority"))
    add("unknown identity", {"identity": False}, ("observe", "identity"))
    add("occupied", {"empty": False}, ("observe", "entry"))
    add("low confidence", {"confidence_pct": 79}, ("observe", "entry"))
    add("unstable", {"stable": False}, ("review", "alternatives"))
    add("insufficient force", {"limit": 1}, ("review", "alternatives"))
    add("insufficient friction", {"mu_low": 1}, ("review", "alternatives"))
    add("invalid type", {"stable": "unknown"}, None)
    add("wrong method", {"method": "c" * 64}, None)
    add("invalid bound", {"mu_low": 101}, None)
    add("compliant route", {"stiffness": 800}, ("prepare", "selected"))
    add("low friction route", {"mu_low": 29}, ("prepare", "selected"))
    payload = "".join(json.dumps(p, separators=(",", ":")) + "\n" for _, p, _ in cases)
    result = subprocess.run([binary], input=payload, text=True, capture_output=True, check=True)
    lines = result.stdout.splitlines()
    if len(lines) != len(cases):
        raise AssertionError("incorrect number of responses")
    for (name, _, expected), line in zip(cases, lines):
        obj = json.loads(line)
        got = None if obj is None else (obj["answer"]["next"], obj["answer"]["reason"])
        if got != expected:
            raise AssertionError(f"{name}: {got} != {expected}")
    print(f"recover_pick: {len(cases)} synthetic boundaries agree")


if __name__ == "__main__":
    main(sys.argv[1])
