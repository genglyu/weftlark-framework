#!/usr/bin/python3
"""Offline synthetic feedback comparison. Executes only the embedded trusted worker."""
import argparse
import json
import math
import os
import select
import statistics
import subprocess
import time

WORKER = r'''
import json, sys, time
for line in sys.stdin:
    q = json.loads(line)
    mode = q["mode"]
    if mode == "silence":
        time.sleep(1)
        continue
    if mode == "late":
        time.sleep(0.15)
    a = 4.0 * (q["goal"] - q["x"]) - 2.0 * q["v"]
    r = dict(generation=q["generation"], sequence=q["sequence"],
             deadline=q["deadline"], acceleration=a)
    if mode == "generation":
        r["generation"] += 1
    if mode == "expired":
        r["deadline"] = 0
    if mode == "boolean":
        r["acceleration"] = True
    print(json.dumps(r), flush=True)
'''

def launch(isolated):
    args = ["/usr/bin/python3", "-I", "-S", "-u", "-c", WORKER]
    if isolated:
        args = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent",
                "--new-session", "--ro-bind", "/usr", "/usr",
                "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", "--tmpfs", "/tmp",
                "--dir", "/work", "--chdir", "/work"] + args
    return subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, close_fds=True,
                            env={"PATH": "/usr/bin:/bin"})

def stop(p):
    p.kill()
    p.communicate()

def clamp(a):
    return max(-2.0, min(2.0, a))

def host_policy(x, v, goal):
    return 0.8 * (goal - x) - 1.5 * v

def advance(x, v, acceleration, dt):
    v = v + clamp(acceleration) * dt
    return x + v * dt, v

def ask(p, seq, x, v, goal, mode, budget_ms, start_ns=None):
    start = time.monotonic_ns() if start_ns is None else start_ns
    deadline = start + int(budget_ms * 1e6)
    q = dict(generation=1, sequence=seq, deadline=deadline, x=x, v=v,
             goal=goal, mode=mode)
    def finish(status, value=None):
        return status, value, (time.monotonic_ns() - start) / 1e6
    try:
        if time.monotonic_ns() >= deadline:
            return finish("timeout")
        p.stdin.write((json.dumps(q) + "\n").encode())
        p.stdin.flush()
        data = bytearray()
        while b"\n" not in data:
            remaining = deadline - time.monotonic_ns()
            if remaining <= 0 or not select.select([p.stdout], [], [], remaining / 1e9)[0]:
                return finish("timeout")
            chunk = os.read(p.stdout.fileno(), 4096)
            if not chunk or len(data) + len(chunk) > 4096:
                return finish("invalid")
            data.extend(chunk)
        r = json.loads(data.split(b"\n", 1)[0])
        if time.monotonic_ns() >= deadline:
            return finish("expired")
        if not isinstance(r, dict):
            return finish("invalid")
        if type(r.get("generation")) is not int or r["generation"] != 1:
            return finish("generation")
        if type(r.get("sequence")) is not int or r["sequence"] != seq:
            return finish("sequence")
        if type(r.get("deadline")) is not int or r["deadline"] != deadline:
            return finish("expired")
        a = r.get("acceleration")
        if type(a) not in (int, float) or not math.isfinite(a):
            return finish("invalid")
        return finish("accepted", a)
    except (OSError, ValueError, TypeError, OverflowError):
        return finish("invalid")

def distribution(values):
    s = sorted(values)
    return dict(n=len(s), median=statistics.median(s),
                p95=s[math.ceil(.95 * len(s)) - 1], max=s[-1])

def run(isolated):
    goal, dt, steps = .75, .02, 100
    x = v = bx = bv = 0.0
    start = time.monotonic_ns()
    p = launch(isolated)
    warm = []
    cold = None
    examples = []
    accepted = 0
    try:
        for seq in range(steps):
            status, a, ms = ask(p, seq, x, v, goal, "normal",
                                100 if seq == 0 else 25,
                                start if seq == 0 else None)
            if seq == 0:
                cold = ms
            else:
                warm.append(ms)
            if status != "accepted":
                # Kill immediately. Never reuse a failed or blocked worker.
                stop(p)
                p = None
                break
            accepted += 1
            if seq in (0, 25, 50, 75, 99):
                local = host_policy(x, v, goal)
                examples.append(dict(step=seq, x=x, v=v, suggested=a,
                                     host_counterfactual=local,
                                     suggested_clamped=clamp(a),
                                     host_clamped=clamp(local)))
            x, v = advance(x, v, a, dt)
            bx, bv = advance(bx, bv, host_policy(bx, bv, goal), dt)
    finally:
        if p is not None:
            stop(p)
    faults = {}
    for mode in ("generation", "expired", "boolean", "late", "silence"):
        p = launch(isolated)
        try:
            status, a, ms = ask(p, 0, 0.0, 0.0, goal, mode, 100 if mode in
                                ("generation", "expired", "boolean") else 30)
            used = a if status == "accepted" else host_policy(0.0, 0.0, goal)
            faults[mode] = dict(status=status, elapsed_ms=ms,
                                fallback_matches_host=advance(0., 0., used, dt) ==
                                advance(0., 0., host_policy(0., 0., goal), dt))
        finally:
            stop(p)
    return dict(mode="bwrap" if isolated else "ordinary_subprocess",
                steps_requested=steps, accepted=accepted,
                complete=accepted == steps,
                final=dict(with_advice=dict(x=x, v=v, error=abs(goal-x)),
                           without_advice=dict(x=bx, v=bv, error=abs(goal-bx))),
                cold_start_roundtrip_ms=cold,
                subsequent_roundtrip_ms=distribution(warm) if warm else None,
                same_state_examples=examples, faults=faults)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", help="Create a new JSON file; refuses to overwrite")
    args = parser.parse_args()
    result = dict(goal=.75, dt_s=.02, steps=100, cold_budget_ms=100,
                  warm_budget_ms=25, fault_timeout_budget_ms=30,
                  actuator_limit=2,
                  timing="Host monotonic clock; offline fixed-step simulation waits for each reply. No realtime scheduling.",
                  isolation="bwrap --unshare-all, read-only /usr, tmpfs /tmp, empty /work, no project or device mounts",
                  runs=[run(False), run(True)])
    output = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.out:
        with open(args.out, "x", encoding="utf-8") as f:
            f.write(output)
    else:
        print(output, end="")

if __name__ == "__main__":
    main()
