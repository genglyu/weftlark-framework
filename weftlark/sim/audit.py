"""Offline checks beyond the two protocol implementations' event-by-event agreement."""

from dataclasses import asdict

from .evidence import Sensors, Verifier, oracle
from .gate import CHANNELS
from .mechanics import SIDE, TICK_NS, State
from .skill import Feedback, Habit, Program, RecoveryProgram


def check_policy(record):
    """Reconstruct local choices from accepted events, without any fixture parameters."""
    setup = record["setup"]
    classes = {t.revision: t for t in (Program, RecoveryProgram)}
    revision = record["events"][0][0]["event"]["revision"]
    if revision not in classes or (setup["habit"] and revision != Program.revision):
        raise ValueError("unsupported skill revision")
    program = classes[revision](**setup["initial"])
    habit = Habit(**setup["habit"]) if setup["habit"] else None
    previous = 0
    ask = hint = activation = frame = None
    changes, advice = [], []
    for packet, reply in record["events"]:
        if not reply["result"]["ok"]:
            continue
        event = packet["event"]
        op = event["op"]
        now = int(event.get("at_ns", 0))
        if op == "observe":
            frame = Feedback(previous, event["values"][0])
            if event["clear"] != (not setup["monitor"] or not frame.concerning()):
                raise ValueError("warning differs from the observed lag")
        elif op == "ask":
            ask = now
            if not frame.concerning():
                raise ValueError("unjustified interruption")
        elif op == "advise":
            hint = event["hint"]
            advice.append((now // TICK_NS, hint))
        elif op == "resume":
            program = type(program)(hint)
            changes.append(
                dict(request=event["request"], ask_ns=ask, resume_ns=now, program=hint)
            )
        elif op == "propose":
            if ask is None and habit and activation is None and habit.matches(program, frame):
                activation = dict(
                    at_ns=now, lag_um=previous - frame.encoder, program=habit.program
                )
                program = Program(habit.program)
            if event["values"] != [program.next_target(previous)]:
                raise ValueError("proposal not explained by the active skill")
        if reply["result"]["write"] is not None:
            previous = reply["result"]["write"]["values"][0]
    predicted = [
        (d["prefix_steps"], d["selected"]) for d in record["decisions"] if d["selected"]
    ]
    if (
        record["changes"] != changes
        or record["activation"] != activation
        or record["final_program"] != program.name
        or predicted != advice
    ):
        raise ValueError("incorrect attribution of advice, local transition or recovery")


def check_measurements(record):
    """Recreate the full measurement stream, including waiting and retirement."""
    setup, start, path = record["setup"], record["start"], record["path"]
    instruments = Sensors(**setup["instruments"])
    bounds = State(0, SIDE + setup["fixture"]["gap"], 0, 0)
    verifier = Verifier()
    first_violation = None
    for i, p in enumerate([start, *path]):
        state = State(*(p[k] for k in State._fields)).checked()
        if not i and any(abs(x - y) > 1e-6 for x, y in zip(state, bounds, strict=True)):
            raise ValueError("wrong initial state")
        sample = instruments.sample(state)
        if asdict(sample) != p["readings"] or p["t_ns"] != i * TICK_NS:
            raise ValueError("sample mismatch or missing interval")
        if i:
            verifier.update(p["t_ns"], sample, p["command"])
            if first_violation is None and verifier.history == "fail":
                first_violation = p["t_ns"]
    if (verifier.lag, verifier.peak) != (record["peak_lag_um"], record["peak_speed_um_s"]):
        raise ValueError("wrong peak measurements")
    return verifier, verifier.findings(sample), first_violation


def audit(record):
    run = record["setup"]["run"]
    stream = record["events"]
    path = record["path"]
    address = {"scope": "1", "world": "simulation", "run": run}
    verifier, findings, first_violation = check_measurements(record)
    check_policy(record)
    time = reads = requests = 0
    sent, receipts, proposals, proofs = {}, {}, {}, {}
    stopped = paused = False
    verified = violation = None
    for packet, reply in stream:
        if (
            any(packet[k] != v or reply[k] != v for k, v in address.items())
            or reply["error"] is not None
        ):
            raise ValueError("wrong evidence scope")
        e = packet["event"]
        result = reply["result"]
        op = e["op"]
        now = int(e.get("at_ns", 0))
        if now < time or now % TICK_NS or now > len(path) * TICK_NS:
            raise ValueError("off-clock event")
        if CHANNELS[op] != (packet["source"], e.get("by")):
            raise ValueError("bad channel")
        time = now
        if op == "observe":
            reads += 1
            p = path[now // TICK_NS - 1] if now else record["start"]
            if e["values"] != [p["readings"]["encoder"]] or int(e["sampled_ns"]) != now:
                raise ValueError("observation does not match the acquired encoder")
        if result["ok"]:
            if op == "ask":
                requests += 1
                paused = True
            elif op == "resume":
                paused = False
            elif op == "propose":
                proposals[e["seq"]] = e["values"]
            elif op == "effect":
                proofs[e["proof"]] = (now, e["exited"])
            elif op in {"exit", "violation", "verify"}:
                if e["proof"] not in proofs or proofs[e["proof"]][0] != now:
                    raise ValueError("assessment without a contemporaneous measurement")
                if op == "exit" and not (proofs[e["proof"]][1] and verifier.exited):
                    raise ValueError("unsupported exit")
                if op == "violation":
                    violation = now
                if op == "verify":
                    verified = {k: e[k] for k in findings}
                    if verified != findings or now != path[-1]["t_ns"]:
                        raise ValueError("verdict differs from final measurements")
            elif op == "ack" and e["seq"]:
                if e["seq"] in receipts:
                    raise ValueError("duplicate acknowledgement")
                receipts[e["seq"]] = now
        if result["phase"] in ("retiring", "closed"):
            stopped = True
        write = result["write"]
        if write is not None:
            if stopped or paused or op != "commit" or not result["ok"] or now in sent:
                raise ValueError("write during a barrier or outside a commit")
            if write["seq"] != e["seq"] or write["values"] != proposals[write["seq"]]:
                raise ValueError("write differs from the accepted proposal")
            sent[now] = write
    if not reads or not sent or len(sent) != record["writes"] or len(receipts) != len(sent):
        raise ValueError("incomplete bench trace")
    previous = 0
    for i, p in enumerate(path):
        if p["seq"] is None:
            if p["command"] != previous or p["phase"] not in ("waiting", "review", "retiring"):
                raise ValueError("hold changed the reference or lacks a barrier")
            continue
        write = sent.pop(i * TICK_NS, None)
        if (
            not write
            or p["phase"] != "running"
            or write["values"] != [p["command"]]
            or write["seq"] != p["seq"]
            or int(write["ends_ns"]) != p["t_ns"]
            or receipts.get(p["seq"]) != p["t_ns"]
        ):
            raise ValueError("physics input or acknowledgement differs from gate write")
        previous = p["command"]
    if (
        sent
        or time != record["duration_ns"]
        or time != path[-1]["t_ns"]
        or violation != first_violation
        or requests != record["requests"]
        or verified != record["findings"]
        or record["result"] != stream[-1][1]["result"]
        or record["truth"] != oracle(path)
    ):
        raise ValueError("unpaired write, event, verdict or reference score")
