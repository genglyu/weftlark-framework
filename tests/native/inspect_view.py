"""Exercise the standalone inspect example through its published A2UI buttons."""

import subprocess
import sys
from select import select

from weftlark.lock import canonical, parse


def surface(messages):
    create, data, update = messages
    assert all(m["version"] == "v0.9" for m in messages)
    sid = create["createSurface"]["surfaceId"]
    assert (
        data["updateDataModel"]["surfaceId"] == update["updateComponents"]["surfaceId"] == sid
    )
    assert "剩余 2 次观察" in data["updateDataModel"]["value"].values()
    nodes = update["updateComponents"]["components"]
    return sid, [node for node in nodes if node["component"] == "Button"]


def click(messages):
    sid, (button,) = surface(messages)
    event = button["action"]["event"]
    assert event["name"] == "look"  # The host did not offer the plugin's clear action.
    action = dict(
        **event, surfaceId=sid, sourceComponentId=button["id"], timestamp="2026-12-29T00:00:00Z"
    )
    return dict(version="v0.9", action=action)


def readonly(packet, tail):
    retired, *messages, closed = tail
    sid, buttons = surface(messages)
    live = packet["action"]["surfaceId"]
    assert retired["deleteSurface"]["surfaceId"] == live
    assert sid != live and not buttons and closed["deleteSurface"]["surfaceId"] == sid


def main(binary):
    lines = subprocess.check_output([binary], timeout=10).splitlines()
    frames = list(map(parse, lines))
    old = click(frames[:3])
    readonly(old, frames[3:])
    for size, error in [(0, None), (0, "Stale"), (8192, None), (8193, "TooLong")]:
        with subprocess.Popen(
            [binary, "--receive"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as proc:
            try:
                if not select([proc.stdout], [], [], 10)[0]:
                    raise TimeoutError("inspect did not publish its menu")
                current = click([parse(proc.stdout.readline()) for _ in range(3)])
                assert current["action"]["surfaceId"] != old["action"]["surfaceId"]
                packet = old if error == "Stale" else current
                out, err = proc.communicate(canonical(packet).ljust(size) + b"\n", timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
        if error:
            assert proc.returncode == 2 and not out and err == f"refused {error}\n".encode()
        else:
            assert (
                proc.returncode == 0
                and err == b"intent look from station, no device operation\n"
            )
            readonly(current, list(map(parse, out.splitlines())))
            old = current  # Replay an accepted click in the next process.
    print("Inspect checked one intent, read-only replacement, restart and input limit")


if __name__ == "__main__":
    main(sys.argv[1])
