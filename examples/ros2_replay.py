"""Replay the same offline records directly and over two isolated ROS 2 topics.

A single read-only script is mounted in the container. Its relay cannot reach
an execution session. Only the host-side offline Rust peer computes decisions.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from array import array
from collections import Counter
from pathlib import Path


def relay():
    import rclpy
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.utilities import get_rmw_implementation_identifier
    from std_msgs.msg import UInt8MultiArray

    rclpy.init(args=[])
    executor = SingleThreadedExecutor()
    nodes = [rclpy.create_node("replay_source"), rclpy.create_node("replay_sink")]
    boxes = [[], []]
    pubs = []

    def wait(condition):
        deadline = time.monotonic() + 15
        while not condition():
            if time.monotonic() >= deadline:
                raise TimeoutError("missing ROS 2 endpoint or message")
            executor.spin_once(timeout_sec=0.05)

    try:
        for i, name in enumerate(("record", "decision")):
            topic = f"/weftlark_offline/{name}"
            pub = nodes[i].create_publisher(UInt8MultiArray, topic, 1)
            nodes[1 - i].create_subscription(UInt8MultiArray, topic, boxes[i].append, 1)
            pubs.append(pub)
            executor.add_node(nodes[i])
        wait(lambda: all(pub.get_subscription_count() == 1 for pub in pubs))
        print(
            json.dumps(
                dict(distro=os.getenv("ROS_DISTRO"), rmw=get_rmw_implementation_identifier())
            ),
            flush=True,
        )
        for index, line in enumerate(sys.stdin.buffer):
            if not line.endswith(b"\n"):
                raise ValueError("unterminated frame")
            i = index % 2
            msg = UInt8MultiArray()
            msg.data = array("B", line[:-1])
            pubs[i].publish(msg)
            box = boxes[i]
            wait(lambda box=box: bool(box))
            if len(box) != 1 or boxes[1 - i]:
                raise ValueError("unexpected duplicate")
            sys.stdout.buffer.write(box.pop().data.tobytes() + b"\n")
    finally:
        executor.shutdown()
        for node in nodes:
            node.destroy_node()
        rclpy.shutdown()


def trials(release, wide):
    from examples.python_peer import Peer
    from protocol import conformance as c

    sys.path.insert(0, str(c.ROOT))
    suites = [
        ("base", c.traces, "replay", []),
        ("scope", c.scoped_traces, "replay", ["--scope", "trial.1"]),
        ("lock", c.lock_traces, "lock", []),
        ("learning", c.learning_traces, "learn", []),
        ("forecast", c.forecast_traces, "forecast", []),
        ("sampling", c.sampling_traces, "sampling", []),
        ("collective", c.collective_traces, "collective", []),
    ]
    for label, source, bin_name, args in suites:
        command = [str(release / ("weftlark-" + bin_name)), *args]
        for key, _, incoming, expected in source():
            yield label, key, command, incoming, expected
    command = [str(release / "weftlark-replay")]
    frames = c.read("base/suite.json")["frames"]
    for at in ("3", "8"):
        lines = [c.dump(frames[k]) for k in ("config", "grant", "o1", "p1")]
        lines.append(c.dump(frames["c1"] | {"at_ns": at}))
        peer = Peer()
        expected = [peer.process(v) for v in lines]
        if (expected[-1]["write"] is not None) != (at == "3") or (
            at == "8" and expected[-1]["code"] != "invalid_window"
        ):
            raise AssertionError(expected[-1])
        yield "arrival", "commit." + at, command, lines, expected
    if wide:
        from tests.native.dimensions import group

        lines = [c.dump(e) for e, _ in group(3, 65_537, 8)]
        peer = Peer()
        yield "large", "axes.65537", command, lines, [peer.process(v) for v in lines]


def execute(command, frames):
    result = subprocess.run(
        command, input=b"\n".join(frames) + b"\n", capture_output=True, check=True, timeout=30
    )
    return result.stdout.removesuffix(b"\n").split(b"\n")


def evaluate(release, image, wide):
    from weftlark.lock import canonical, digest, parse, require

    platform, image_id = subprocess.check_output(
        ["docker", "image", "inspect", image, "--format", "{{.Os}}/{{.Architecture}} {{.Id}}"],
        text=True,
    ).split()
    items = []
    pairs = []
    cases, counts = Counter(), Counter()
    for label, key, command, lines, expected in trials(release, wide):
        frames = [line.encode() for line in lines]
        direct = execute(command, frames)
        for request, reply, want in zip(frames, direct, expected, strict=True):
            require(canonical(parse(reply)) == canonical(want), "unexpected_decision." + key)
            pairs.extend([request, reply])
        items.append((key, command, len(frames)))
        cases[label] += 1
        counts[label] += len(frames)
    payload = b"\n".join(pairs) + b"\n"
    command = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--platform",
        platform,
        "--network",
        "none",
        "-i",
        "-e",
        "ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST",
        "-e",
        "ROS_DOMAIN_ID=91",
        "-v",
        f"{Path(__file__).resolve()}:/relay.py:ro",
        image_id,
        "python3",
        "-B",
        "/relay.py",
        "--relay",
    ]
    proc = subprocess.run(
        command, input=payload, stdout=subprocess.PIPE, timeout=240, check=True
    )
    meta, _, received = proc.stdout.partition(b"\n")
    require(received == payload, "changed_frames")
    lines = received.removesuffix(b"\n").split(b"\n")
    cursor = 0
    for key, cmd, n in items:
        end = cursor + 2 * n
        require(
            execute(cmd, lines[cursor:end:2]) == lines[cursor + 1 : end : 2],
            "changed_outcome." + key,
        )
        cursor = end
    require(cursor == len(lines), "extra_payload")
    return dict(
        image=image_id,
        platform=platform,
        **parse(meta),
        cases=cases,
        events=counts,
        messages=len(lines),
        max_query_bytes=max(map(len, lines[::2])),
        max_reply_bytes=max(map(len, lines[1::2])),
        sha256=digest(received),
        bytes_including_lf=len(received),
    )


def main():
    from examples import default_adapter

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="ros:jazzy-ros-base")
    parser.add_argument("--release", type=Path, default=default_adapter().parent)
    parser.add_argument("--wide", action="store_true")
    options = parser.parse_args()
    print(json.dumps(evaluate(options.release, options.image, options.wide), indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--relay"]:
        relay()
    else:
        main()
