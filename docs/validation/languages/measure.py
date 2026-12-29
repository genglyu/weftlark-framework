"""Measure hot calls for the narrow, bounded, integer rail decision. No timing of I/O."""

import json
import os
import platform
import random
from ctypes import CDLL, POINTER
from ctypes import c_int32 as I
from ctypes import c_size_t as Size
from pathlib import Path
from statistics import median
from time import perf_counter_ns as clock


def python_tick(cmd, enc, slow, trigger):
    gap = cmd - enc
    if gap > 9500 or gap < -9500:
        return -1
    mode = 1 if gap >= trigger else slow
    rate = 700 if mode == 1 else 1600
    left = 120000 - cmd
    ramp = left // 8
    if ramp < 100:
        ramp = 100
    if ramp > rate:
        ramp = rate
    if ramp > left:
        ramp = left
    return (cmd + ramp) * 2 + mode


def python_run(src, n, dst, m, trigger):
    if n != m:
        return -2
    y, count = 0, 0
    for i, x in enumerate(src):
        if x == -1000000:
            y = 0
        else:
            y = python_tick(y // 2, x, y % 2, trigger)
            if y == -1:
                count += 1
        dst[i] = y
    return count


def prepare(name, lib):
    lib.rail_tick.argtypes = (I, I, I, I)
    lib.rail_tick.restype = I
    lib.rail_run.argtypes = (POINTER(I), Size, POINTER(I), Size, I)
    lib.rail_run.restype = I
    if name == "blood":
        for symbol in ["blood_thread_enter", "blood_last_trap_code", "blood_thread_leave"]:
            f = getattr(lib, symbol)
            f.argtypes = ()
            f.restype = I if symbol != "blood_thread_leave" else None
        if lib.blood_thread_enter() != 0:
            raise ValueError("Blood thread registration")
        return lib.blood_last_trap_code


def main():
    src, wanted = json.loads(Path("data.json").read_text())
    n = len(src)
    frames = n - src.count(-1000000)
    if n != len(wanted) or frames == 0:
        raise ValueError("incomplete replay input")
    count = wanted.count(-1)
    print(platform.python_version(), platform.platform(), os.sched_getaffinity(0))
    print("episodes", n - frames, "frames", frames, "requests", count)
    libs = {k: CDLL(f"./lib{k}.so") for k in ("cpp", "rust", "blood")}
    batch = {"python": (python_run, src, [0] * n, None)}
    step = {"python": (python_tick, None)}
    buf = I * n
    native_src = buf(*src)
    for name, lib in libs.items():
        check = prepare(name, lib)
        batch[name] = (lib.rail_run, native_src, buf(), check)
        step[name] = (lib.rail_tick, check)
    results = {}

    def replay(name):
        fn, a, b, trap = batch[name]
        requests = fn(a, n, b, n, 8580)
        if trap and trap():
            raise ValueError("Blood batch trap")
        return requests

    def individual(name):
        fn, trap = step[name]
        pyout = per_step[name]
        y, requests = 0, 0
        for i, x in enumerate(src):
            if x == -1000000:
                y = 0
            else:
                y = fn(y // 2, x, y % 2, 8580)
                if trap and trap():
                    raise ValueError("Blood step trap")
                if y == -1:
                    requests += 1
            pyout[i] = y
        return requests

    per_step = {name: [0] * n for name in step}

    def verify(mode, name):
        got = per_step[name] if mode == "tick" else list(batch[name][2])
        if wanted != got:
            i = next(i for i, (a, b) in enumerate(zip(wanted, got, strict=True)) if a != b)
            raise ValueError((mode, name, "mismatch", i, src[i], wanted[i], got[i]))

    try:
        # At the warning boundary a step is still allowed, in either direction.
        for name, (tick, trap) in step.items():
            for lag, expected in (
                (-9501, -1),
                (-9500, 48000),
                (8579, 48000),
                (8580, 46201),
                (9500, 46201),
                (9501, -1),
            ):
                y = tick(22400, 22400 - lag, 0, 8580)
                if trap and trap():
                    raise ValueError("Blood boundary trap")
                assert y == expected, (name, lag, expected, y)
        rng = random.Random(20261229)
        for mode, fn in [("batch", replay), ("tick", individual)]:
            result = results[mode] = {key: [] for key in libs | {"python": None}}
            for name in result:
                for _ in range(3):
                    assert fn(name) == count
                    verify(mode, name)
            for _ in range(25):
                candidates = list(result)
                rng.shuffle(candidates)
                for name in candidates:
                    repeats = 40 if mode == "batch" and name != "python" else 2
                    t0 = clock()
                    for _ in range(repeats):
                        requests = fn(name)
                    ns = clock() - t0
                    assert requests == count
                    verify(mode, name)
                    result[name].append(ns / frames / repeats)
            print(mode, "ns/frame including reset, median [min,max] across 25 samples")
            for name, t in result.items():
                print(name, round(median(t), 2), [round(x, 2) for x in (min(t), max(t))])
        Path("samples.json").write_text(json.dumps(results, indent=2) + "\n")
    finally:
        libs["blood"].blood_thread_leave()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    main()
