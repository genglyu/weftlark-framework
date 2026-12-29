"""Cold restart with only a selected release, simulator adapter and SDK.

Copy a small trusted runtime to a fresh directory. No study archive, editable
workspace, authoring package, tool, notes or other candidates are installed.
This tests dependencies. A temporary directory alone is not a sandbox.
"""

import shutil
import subprocess
import sys
from pathlib import Path

RUNTIME = (
    "weftlark/__init__.py",
    "weftlark/lock.py",
    "weftlark/sim/__init__.py",
    "weftlark/sim/native.py",
    "weftlark/sim/roboharness.py",
    "examples/__init__.py",
    "examples/roboharness_probe.py",
    "examples/authoring/__init__.py",
    "examples/authoring/policy.py",
    "examples/authoring/judge.py",
    "examples/authoring/bench.py",
)


def restart(source, h, target, release, conditions):
    import _weftlark

    from weftlark.lock import Archive, canonical, parse, require

    root = Path(__file__).resolve().parents[2]
    target.mkdir(exist_ok=False)
    for name in RUNTIME:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target / name)
    shutil.copyfile(__file__, target / "play.py")
    shutil.copyfile(_weftlark.__file__, target / Path(_weftlark.__file__).name)
    vault = Archive(target / "objects")
    for key in (release, *h.get(release)["artifacts"].values()):
        if key is not None:
            require(vault.put(h.archive.read(key)) == key, "bad_installation")
    packet = dict(sdk=h.scope["subject"], release=release, conditions=conditions)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "play.py", str(source.resolve())],
        cwd=target,
        input=canonical(packet),
        capture_output=True,
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace"))
    rows = parse(result.stdout)
    require(
        [r["scene"] for r in rows] == conditions
        and all(r["release"] == release and r["sdk"] == packet["sdk"] for r in rows),
        "wrong_trial",
    )
    return rows


def play():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from examples.authoring import bench
    from weftlark.lock import Archive, canonical, parse, require

    args = parse(sys.stdin.buffer.read())
    sdk = args["sdk"]
    bench.setup(Path(sys.argv[1]), sdk)
    vault = Archive("objects")
    rows = [
        bench.run_trial(vault, sdk, s, f"{sdk}.restart.{i}", args["release"])
        for i, s in enumerate(args["conditions"])
    ]
    for name in ("weftlark.authoring", "weftlark.learning", "weftlark.deliver"):
        require(name not in sys.modules, "unexpected_dependency")
    sys.stdout.buffer.write(canonical(rows))


if __name__ == "__main__":
    play()
