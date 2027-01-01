"""Check the two Crossing builds against a finite route grammar and a fixed clock."""

import subprocess
import sys
from collections import Counter
from itertools import product
from pathlib import Path
from select import select

from weftlark.lock import canonical, parse

DUE = {"clear": 2, "mist": 3, "gale": 3}
LANES = ("north", "south")
LABEL = {
    "scout": "派侦察鸟探路",
    "pack": "携带折叠桥",
    "north": "走北岸",
    "south": "走南岸",
    "repair": "原地修桥",
    "return": "折回出发台",
    "deliver": "送达巢台",
}
CATALOG = "https://a2ui.org/specification/v0_9/catalogs/basic/catalog.json"


def expect(label, actual, expected):
    if canonical(actual) != canonical(expected):
        raise AssertionError((label, actual, expected))


def routes(lesson, lane):
    """Enumerate complete trips. Every legal menu is a projection of this set."""
    broken = "south" if lane == "north" else "north"
    for start in [(), ("scout",)] if lesson != "clear" else [()]:
        yield start + (lane, "deliver")
        yield start + (broken, "repair", "deliver")
        back = start + (broken, "return")
        yield back + (lane, "deliver")
        yield back + (broken, "repair", "deliver")
        if lesson == "gale":
            for side in LANES:
                yield back + ("pack", side, "deliver")
    if lesson == "gale":
        for prep, side in product([("pack",), ("scout", "pack"), ("pack", "scout")], LANES):
            yield prep + (side, "deliver")


def policy(lesson, lane, strategy="Direct"):
    if lesson == "clear":
        return (lane, "deliver")
    if strategy == "Direct":
        return ("north", "deliver") if lane == "north" else ("north", "repair", "deliver")
    if strategy == "Adaptive" and lesson == "gale":
        return ("pack", "north", "deliver")
    return ("scout", lane, "deliver")


def cost(lesson, action):
    return 2 if action == "repair" or (action == "scout" and lesson == "gale") else 1


def batch(plain, view):
    expected = ["lesson,lane,strategy,tick,on_time"]
    passes = Counter()
    for lesson, lane, name in product(DUE, LANES, ("Direct", "Survey", "Adaptive")):
        plan = policy(lesson, lane, name)
        assert plan in routes(lesson, lane)
        tick = sum(cost(lesson, a) for a in plan)
        ok = tick <= DUE[lesson]
        passes[name] += ok
        expected.append(f"{lesson.title()},{lane.title()},{name},{tick},{str(ok).lower()}")
    for binary in (plain, view):
        for args in ([], ["--batch"]):
            out = subprocess.check_output([binary, *args], timeout=10)
            expect(binary, out.decode().splitlines(), expected)
    if not Path(plain).samefile(view):
        for mode in ("--watch", "--stdio"):
            result = subprocess.run([plain, mode], capture_output=True, input=b"", timeout=10)
            assert result.returncode == 2 and not result.stdout
    return passes


def timeline(lesson, steps):
    tick, log = 0, []
    for action, actor, _ in steps:
        end = tick + cost(lesson, action)
        log.append(dict(actor=actor, action=action, label=LABEL[action], start=tick, end=end))
        tick = end
    return dict(tick=tick, history=log)


def state(lesson, lane, steps):
    """Compute the entire public observation from the played prefix, without an agenda."""
    path = tuple(a for a, _, _ in steps)
    n = len(path)
    trips = [p for p in routes(lesson, lane) if p[:n] == path]
    assert trips, (lesson, lane, path)
    menu = {p[n] for p in trips if len(p) > n}
    taken = next((a for a in reversed(path) if a in LANES), None)
    known = lane if lesson == "clear" or taken or "scout" in path else None
    last = next((a for a in reversed(path) if a in (*LANES, "return")), None)
    place = "nest" if not menu else "bank" if last in LANES else "dock"
    run = timeline(lesson, steps)
    recommended = delivered = comparison = None
    if place == "nest":
        delivered = run["tick"] <= DUE[lesson]
        # All steps preceding the first intervention followed Direct, so the
        # unmodified continuation has the same history as Direct from tick zero.
        comparison = timeline(lesson, [(a, "agent", None) for a in policy(lesson, lane)])
    elif place == "bank":
        recommended = "deliver" if "deliver" in menu else "repair"
    else:
        recommended = known or "north"
    return dict(
        lesson=lesson,
        due=DUE[lesson],
        place=place,
        path=taken,
        open=known,
        side=last if place == "bank" else None,
        equipped="pack" in path,
        scouted="scout" in path,
        fixed="repair" in path,
        recommended=recommended,
        delivered=delivered,
        comparison=comparison,
        **run,
    ), menu


def surface(messages, scene, previous, menu, watch=False):
    """Read the actual Basic Catalog tree and turn its button events into client actions."""
    if previous:
        deleted, *messages = messages
        expect("retire", deleted, dict(version="v0.9", deleteSurface={"surfaceId": previous}))
    create, data, layout = messages
    sid = create["createSurface"]["surfaceId"]
    assert sid.rsplit(".", 1)[1] == str(scene["revision"] + 1)
    if previous:
        assert sid.rsplit(".", 1)[0] == previous.rsplit(".", 1)[0]
    for msg, key in zip(
        messages, ("createSurface", "updateDataModel", "updateComponents"), strict=True
    ):
        assert msg.keys() == {"version", key} and msg["version"] == "v0.9"
        assert msg[key]["surfaceId"] == sid
    assert create["createSurface"]["catalogId"] == CATALOG
    assert data["updateDataModel"]["path"] == "/"
    values = data["updateDataModel"]["value"].copy()
    components = layout["updateComponents"]["components"]
    nodes = {node["id"]: node for node in components}
    assert len(nodes) == len(components)
    panels = {
        "observer": set(),
        "choices": menu,
        "transport": {"next", "reset"},
        "lessons": set(DUE),
    }
    if menu:
        panels["transport"].add("step")
    if scene["history"]:
        panels["transport"].add("undo")
    root = nodes.pop("root")
    assert root["component"] == "Column"
    assert root["children"] == [f"panel.{name}" for name in panels]
    buttons = {}
    for plugin, allowed in panels.items():
        panel = nodes.pop(f"panel.{plugin}")
        assert panel["component"] == "Column"
        names, lines = set(), []
        for child in panel["children"]:
            node = nodes.pop(child)
            if node["component"] == "Text":
                lines.append(values.pop(node["text"]["path"].removeprefix("/")))
                continue
            assert node["component"] == "Button"
            label = nodes.pop(node["child"])
            assert label["component"] == "Text" and label["text"]
            event = node["action"]["event"]
            name = event["name"]
            assert name not in buttons
            names.add(name)
            context = dict(branch=f"b{scene['branch']}", point=f"p{scene['revision']}")
            expect("context", event["context"], context)
            if plugin == "choices":
                assert label["text"] == f"{LABEL[name]} · {cost(scene['lesson'], name)} 拍"
            action = dict(
                **event,
                surfaceId=sid,
                sourceComponentId=child,
                timestamp="2026-12-29T00:00:00Z",
            )
            buttons[name] = (plugin, dict(version="v0.9", action=action))
        assert lines and names == (set() if watch else allowed), (plugin, names, allowed)
        if plugin == "observer":
            assert lines[1] == f"第 {scene['tick']} 拍 · 最迟第 {scene['due']} 拍送达"
            evidence = {None: "原桥状态未知", "north": "北岸原桥完好", "south": "南岸原桥完好"}
            assert lines[2] == evidence[scene["open"]]
            if menu:
                assert lines[3:] == [f"原策略建议{LABEL[scene['recommended']]}"]
            else:
                assert lines[0] == ("按期送达" if scene["delivered"] else "超期送达")
                assert lines[3:] == [f"同起点原策略第 {scene['comparison']['tick']} 拍送达"]
    assert not nodes and not values
    return sid, buttons


class Client:
    def __init__(self, process):
        self.proc = process
        self.lesson, self.lane = "mist", "south"
        self.revision = self.branch = 0
        self.steps = []
        self.sid = None
        self.blind = {}
        self.check(self.read(), None)

    def read(self):
        if not select([self.proc.stdout], [], [], 10)[0]:
            raise TimeoutError("no crossing response")
        return parse(self.proc.stdout.readline())

    def exchange(self, line):
        self.proc.stdin.write(line + b"\n")
        self.proc.stdin.flush()
        return self.read()

    def send(self, packet):
        return self.exchange(canonical(packet))

    def check(self, frame, receipt):
        assert frame.keys() == {"messages", "receipt", "scene"}
        expected, self.menu = state(self.lesson, self.lane, self.steps)
        expected.update(branch=self.branch, revision=self.revision)
        expect(self.steps, frame["scene"], expected)
        expect("receipt", frame["receipt"], receipt)
        messages = frame["messages"]
        self.sid, self.buttons = surface(messages, expected, self.sid, self.menu)
        # Before a scout or arrival, changing the hidden bridge must not change
        # any rendered data, text, action, layout or recommendation.
        if expected["open"] is None:
            key = self.lesson, expected["equipped"]
            for msg in messages[-3:]:
                for field in msg.keys() - {"version"}:
                    msg[field].pop("surfaceId")
            for node in messages[-1]["updateComponents"]["components"]:
                if node["component"] == "Button":
                    node["action"]["event"].pop("context")
            expect(key, messages[-3:], self.blind.setdefault(key, messages[-3:]))
        self.scene = expected

    def play(self, command):
        plugin, packet = self.buttons[command]
        frame = self.send(packet)
        before = self.branch
        self.revision += 1
        if command != "step":
            self.branch = self.revision
        if command in DUE or command in ("reset", "next"):
            if command in DUE:
                self.lesson = command
            if command == "next":
                self.lane = "south" if self.lane == "north" else "north"
            self.steps.clear()
        elif command == "undo":
            self.steps.pop()
        elif command == "step":
            self.steps.append((self.scene["recommended"], "agent", before))
        else:
            self.steps.append((command, "human", before))
        receipt = {
            "from": before,
            "to": self.branch,
            "point": f"p{self.revision - 1}",
            "source": plugin,
            "actor": "operator",
            "surface": self.sid,
            "requested": command,
            "prefix": self.steps[-1][2] if self.steps else None,
        }
        self.check(frame, receipt)


def walk(client, counts):
    """At every choice also allow the agent to take exactly one step."""
    if not client.menu:
        actors = {actor for _, actor, _ in client.steps}
        kind = "mixed" if len(actors) > 1 else actors.pop()
        counts[kind, client.scene["delivered"]] += 1
        return
    for name in [*sorted(client.menu), "step"]:
        client.play(name)
        walk(client, counts)
        client.play("undo")


def refusals(client, binary):
    packet = client.buttons["step"][1]
    watch = subprocess.check_output(
        [binary, "--watch"], input=canonical(packet) + b"\n", timeout=10
    )
    frame, denied = map(parse, watch.splitlines())
    assert frame["receipt"] is None and denied == {"error": "Inactive"}
    expect("watch", frame["scene"], client.scene)
    watch_sid, _ = surface(frame["messages"], client.scene, None, client.menu, watch=True)
    assert watch_sid != client.sid
    # A valid command past the line bound must be discarded in full. The
    # next line at the exact bound still reaches normal choice validation.
    assert client.exchange(canonical(packet).ljust(8193)) == {"error": "TooLong"}
    unavailable = packet | {"action": packet["action"] | {"name": "deliver"}}
    assert client.exchange(canonical(unavailable).ljust(8192)) == {"error": "Choice"}
    for change, error in [
        (
            {"sourceComponentId": client.buttons["north"][1]["action"]["sourceComponentId"]},
            "Choice",
        ),
        ({"surfaceId": watch_sid}, "Stale"),
        ({"context": {"branch": "b1", "point": "p0"}}, "Stale"),
        ({"context": {"branch": "b0", "point": "p9"}}, "Stale"),
        ({"timestamp": "2026-02-29T00:00:00Z"}, "Message"),
    ]:
        assert client.send(packet | {"action": packet["action"] | change}) == {"error": error}
    sibling = client.buttons["scout"][1]
    client.play("step")
    for old in (packet, sibling):
        assert client.send(old) == {"error": "Stale"}
    client.play("undo")
    assert client.send(packet) == {"error": "Stale"}
    client.play("scout")
    old = client.buttons["south"][1]
    client.play("reset")
    assert client.send(old) == {"error": "Stale"}


def main(plain, view):
    passes = batch(plain, view)
    counts = Counter()
    with subprocess.Popen(
        [view, "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as proc:
        try:
            client = Client(proc)
            refusals(client, view)
            for lesson in DUE:
                client.play(lesson)
                walk(client, counts)
                client.play("next")
                walk(client, counts)
            proc.stdin.close()
            assert proc.wait(timeout=10) == 0 and not proc.stdout.read()
        finally:
            if proc.poll() is None:
                proc.kill()
    assert counts["agent", True] == passes["Direct"]
    summary = []
    for kind, total in (("human", 60), ("agent", 6), ("mixed", 180)):
        assert counts[kind, True] + counts[kind, False] == total
        summary.append(f"{kind} {counts[kind, True]}/{total}")
    print(
        f"Crossing: 18 batch rows {dict(passes)}, {counts.total()} trips, on time {', '.join(summary)}"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
