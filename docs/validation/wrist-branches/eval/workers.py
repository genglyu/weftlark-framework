"""Fresh child per API call or singleton sweep. No held-out truth in any child."""
import multiprocessing as mp
import os
import pickle
import random
import sys
import traceback
import types
from time import process_time_ns as clock

from design import MAX_PACKET, digest, dump, np, require, validate_log

_CONTEXT = mp.get_context("forkserver")
_CONTEXT.set_forkserver_preload(["numpy"])


def pack(state):
    return pickle.dumps(state, protocol=5)


def _learn(policy, state, rgb, opening, label, peers, seed, swapped):
    start = clock()
    before = pickle.loads(state) if state is not None else None
    loaded = clock()
    after, packet, log = policy.step(before, rgb, opening, label, peers, seed, swapped)
    called = clock()
    require(type(packet) is bytes and len(packet) <= MAX_PACKET, "invalid or oversized exchange")
    require(after is not None, "missing updated state")
    frozen = pack(after)
    meta = dict(sha256=digest(packet), bytes=len(packet))
    dump(log)
    exported = clock()
    validate_log(log)
    return (frozen, packet, dict(log=log, packet=meta, load_ns=loaded-start, call_ns=called-loaded,
                                 export_ns=exported-called))


def _infer(policy, state, rgb, opening, single):
    obj = pickle.loads(state)
    frozen = pack(obj)
    elapsed = 0
    result = np.empty((len(rgb), 2), np.float64)
    # In an independent process, visit singleton copies in reverse order.
    spans = [(i, i+1) for i in reversed(range(len(rgb)))] if single else [(0, len(rgb))]
    for i, j in spans:
        im, op = rgb[i:j].copy(), opening[i:j].copy()
        start = clock()
        pred = policy.predict(obj, im, op)
        elapsed += clock() - start
        require(pack(obj) == frozen, "predict mutated state")
        require(isinstance(pred, np.ndarray) and pred.shape == (j-i, 2)
                and pred.dtype.kind in "iuf" and np.isfinite(pred).all(), "invalid prediction array")
        result[i:j] = pred
    return elapsed, result


def _child(out, code, op, args):
    try:
        require(len(os.listdir("/proc/self/task")) == 1, "worker is not single threaded")
        random.seed(0)
        np.random.seed(0)
        np.random.default_rng(0)
        policy = sys.modules["policy"] = types.ModuleType("policy")
        exec(compile(code, "policy.py", "exec"), policy.__dict__)

        # Guard accidental side effects inside the reviewed entry points.
        # This is a reproducibility check, not a sandbox for untrusted programs.
        active = True

        def guard(event, args):
            if active and (event in ("open", "subprocess.Popen", "os.fork", "os.system",
                                     "os.listdir", "os.scandir") or event.startswith("socket.")):
                raise RuntimeError(f"forbidden runtime event {event}")

        sys.addaudithook(guard)
        try:
            if op == "step":
                result = _learn(policy, *args)
            else:
                result = _infer(policy, *args, single=op == "single")
        finally:
            active = False
        require(len(os.listdir("/proc/self/task")) == 1, "policy started extra threads")
        out.send((True, result))
    except BaseException:
        out.send((False, traceback.format_exc()))
    finally:
        out.close()


def call(code, op, *args):
    require(op in ("step", "batch", "single"), op)
    reader, writer = _CONTEXT.Pipe(duplex=False)
    p = _CONTEXT.Process(target=_child, args=(writer, code, op, args))
    p.start()
    writer.close()
    try:
        if not reader.poll(30):
            raise TimeoutError(f"{op} wall timeout")
        ok, result = reader.recv()
        require(ok, result if not ok else "")
        return result
    finally:
        reader.close()
        p.join(1)
        if p.is_alive():
            p.kill()
            p.join()
        p.close()
