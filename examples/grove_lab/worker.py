"""One phase per process. For reviewed, trusted pure Python only. This is not a sandbox."""
import json
import sys


def measured(fn, *args):
    filename = fn.__code__.co_filename
    count = 0

    def trace(code, offset):
        nonlocal count
        if code.co_filename == filename:
            count += 1
            if count > 50_000:
                raise ValueError("per-call opcode budget exceeded")

    monitor = sys.monitoring
    monitor.use_tool_id(4, "grove-counter")
    monitor.register_callback(4, monitor.events.INSTRUCTION, trace)
    monitor.set_events(4, monitor.events.INSTRUCTION)
    try:
        result = fn(*args)
    finally:
        monitor.set_events(4, 0)
        monitor.register_callback(4, monitor.events.INSTRUCTION, None)
        monitor.free_tool_id(4)
    if not count:
        raise RuntimeError("Python opcode tracing unavailable")
    return result, count


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def valid(value):
    if type(value) in (int, bool, str, float, type(None)):
        return True
    if type(value) is list:
        return all(valid(v) for v in value)
    if type(value) is dict:
        return all(type(k) is str and valid(v) for k, v in value.items())
    return False


def main():
    request = json.loads(sys.stdin.buffer.read())
    env = {"__name__": "grove_candidate"}
    exec(compile(request["source"], "<candidate>", "exec"), env)
    phase = request["phase"]
    output = []
    for args in request["inputs"]:
        before = canonical(args)
        value, ops = measured(env[phase], *args)
        if before != canonical(args):
            raise ValueError("input mutation")
        if not valid(value) or len(canonical(value)) > 2048:
            raise ValueError("invalid or too large result")
        if phase == "decide":
            if (type(value) is not dict or set(value) != {"action", "doubt"} or
                    value["action"] not in ("A", "B", "C", None) or type(value["doubt"]) is not bool):
                raise ValueError("invalid proposal")
        if phase == "review" and type(value) is not bool:
            raise ValueError("invalid review")
        output.append([value, ops])
    sys.stdout.buffer.write(canonical(output))


if __name__ == "__main__":
    main()
