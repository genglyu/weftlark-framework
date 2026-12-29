"""Private synchronous pipe between one Rust LocalSkill and one isolated Dex lab.

The child sees no evaluator, truth, future sample or holdout case label. Only
acknowledge after the client has returned the exact committed control vector.
A broken pipe or ambiguous write terminates this trial. Never retry the write.
"""

import select
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from examples import roboharness_probe
from examples.authoring import bench, judge, policy
from weftlark.lock import canonical, parse, require
from weftlark.sim.roboharness import JointPosition


def exchange(child, table, goal, sense, apply):
    def read():
        require(select.select([child.stdout], [], [], 5)[0], "sim_timeout")
        raw = child.stdout.readline(4096)
        require(raw.endswith(b"\n"), "no_response")
        return parse(raw)

    def send(payload):
        data = canonical(payload) + b"\n"
        require(child.stdin.write(data) == len(data), "short_write")
        child.stdin.flush()

    send(dict(table=policy.validate(table), goal=goal))
    readings, writes = [], []
    for tick in range(policy.STEPS):
        require(canonical(read()) == canonical(dict(sense=tick)), "unexpected_read")
        q = sense(tick)
        readings.append(q)
        send(dict(tick=tick, position=q))
        event = read()
        if "retired" in event:
            break
        seq = tick + 1
        require(
            event.keys() == {"commit", "values"}
            and type(event["commit"]) is int
            and event["commit"] == seq
            and q is not None,
            "unexpected_write",
        )
        values = event["values"]
        require(apply(values, seq) is True, "no_receipt")
        writes.append(values)
        send(dict(ack=seq))
    else:
        event = read()
    n = len(writes)
    reason = event.get("request")
    require(
        canonical(event) == canonical(dict(retired=n, request=reason))
        and (
            (n == policy.STEPS and reason is None)
            or (n < policy.STEPS and isinstance(reason, str) and reason)
        ),
        "bad_retirement",
    )
    child.stdin.close()
    require(child.wait(timeout=5) == 0 and not child.stdout.read(1), "unterminated_trial")
    return dict(readings=readings, writes=writes, request=reason)


def drive(binary, table, goal, sense, apply):
    with subprocess.Popen(
        [binary, "--simulation"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        try:
            return exchange(child, table, goal, sense, apply)
        finally:
            if child.poll() is None:
                child.kill()


def trial(binary, sdk, scene, table):
    ev, _ = bench.plant(sdk, scene)
    samples = []
    try:
        with TemporaryDirectory() as tmp, roboharness_probe.client_for(Path(tmp), ev) as client:
            binding = JointPosition(
                client, bench.config(), approved_spec=canonical(ev.robot_spec)
            )

            def sense(i):
                return list(binding.sense(i * policy.TICK).values)

            def apply(values, seq):
                ok = binding.apply(values, seq)
                require(ok and ev._steps == seq, "unconfirmed_step")
                samples.append(
                    [
                        [float(x * 1e6) for x in vector]
                        for vector in (ev.data.qpos, ev.data.qvel)
                    ]
                )
                return True

            trace = drive(binary, table, scene["goal"], sense, apply)
            binding.barrier("retired")
            require(
                len(trace["writes"]) == ev._steps == len(samples)
                and binding.done == (len(samples) == policy.STEPS),
                "unconfirmed_retirement",
            )
    finally:
        ev.close()
    # An early stop can prove an earlier violation, never a completed task.
    return trace | dict(truth=samples, grade=judge.grade(samples, scene["goal"]))
