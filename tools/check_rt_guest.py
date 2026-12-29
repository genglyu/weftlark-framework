"""Run the Rust examples and protocol peer in an ephemeral x86-64 PREEMPT_RT guest.

Uses an existing local kernel and KVM. No disks, shared folders, network, host
scheduler changes or hardware drivers. Run only with trusted local executables.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "protocol"))
import conformance  # noqa: E402

INIT = """#!/bin/busybox sh
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
export PATH=/bin LD_LIBRARY_PATH=/lib LC_ALL=C
trap 'busybox poweroff -f' EXIT
set -eu
busybox mount -t sysfs sysfs /sys
busybox mount -t proc proc /proc
busybox uname -a
echo "PREEMPT_RT=$(busybox cat /sys/kernel/realtime)"
test "$(busybox cat /sys/kernel/realtime)" = 1
skills
for flavor in base scope; do
    set --
    if [ "$flavor" = scope ]; then set -- --scope trial.1; fi
    n=0
    for case in /$flavor/*.in; do
        weftlark-replay "$@" < "$case" > /out
        busybox cmp /out "$case.expected"
        n=$((n+1))
    done
    echo "checked $flavor cases=$n"
done
chrt -f 10 /bin/busybox sh -c 'chrt -p $$ && exec periodic'
echo WEFTLARK_GUEST_OK
"""


def fixtures(root, subdir, cases):
    folder = root / subdir
    folder.mkdir()
    count = events = 0
    for _, _, lines, expected in cases:
        path = folder / f"{count}.in"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        # The Rust adapter serializes compact objects in sorted key order.
        golden = [json.dumps(o, sort_keys=True, separators=(",", ":")) for o in expected]
        path.with_suffix(".in.expected").write_text("\n".join(golden) + "\n", encoding="utf-8")
        count += 1
        events += len(lines)
    if not count or not events:
        raise ValueError("missing conformance inputs")
    print(f"{subdir} prepared {count} cases and {events} events", flush=True)
    return f"checked {subdir} cases={count}"


def copy_program(root, path):
    path = Path(path)
    shutil.copy(path, root / "bin" / path.name)
    if path.name == "busybox":  # static init interpreter
        return
    report = subprocess.check_output(["ldd", path], text=True, env=dict(os.environ, LC_ALL="C"))
    if "not found" in report:
        raise ValueError(report)
    for lib in re.findall(r"(/[^ \n]+) \(0x", report):
        dest = root / lib.lstrip("/") if "/ld-linux" in lib else root / "lib" / Path(lib).name
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy(lib, dest)


def run(args, folder):
    root = folder / "fs"
    for name in ("bin", "lib", "proc", "sys", "dev"):
        (root / name).mkdir(parents=True)
    for name in ("weftlark-replay", "examples/skills", "examples/periodic"):
        copy_program(root, args.release / name)
    for name in ("busybox", "chrt"):
        path = shutil.which(name)
        if not path:
            raise FileNotFoundError(name)
        copy_program(root, path)
    init = root / "init"
    init.write_text(INIT)
    init.chmod(0o755)
    checks = [
        fixtures(root, "base", conformance.traces()),
        fixtures(root, "scope", conformance.scoped_traces()),
    ]
    archive = folder / "initramfs"
    files = [str(path.relative_to(root)) for path in sorted(root.rglob("*"))]
    with archive.open("wb") as stream:
        subprocess.run(
            ["cpio", "--quiet", "-o", "-H", "newc", "--owner=0:0"],
            cwd=root,
            input=("\n".join(files) + "\n").encode(),
            stdout=stream,
            check=True,
        )
    flags = []
    if args.bios:
        flags.extend(["-bios", args.bios])
    if args.roms:
        flags.extend(["-L", args.roms])
    result = subprocess.run(
        [
            args.qemu,
            *flags,
            "-machine",
            "pc,accel=kvm",
            "-cpu",
            "host",
            "-smp",
            "2",
            "-m",
            "512M",
            "-nodefaults",
            "-nic",
            "none",
            "-display",
            "none",
            "-serial",
            "stdio",
            "-monitor",
            "none",
            "-no-reboot",
            "-kernel",
            args.kernel,
            "-initrd",
            archive,
            "-append",
            "console=ttyS0 rdinit=/init panic=1 quiet",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=60,
    )
    output = result.stdout.decode(errors="replace")
    print(output.replace("\r", ""), flush=True)
    result.check_returncode()
    for marker in [*checks, "PREEMPT_RT=1", "SCHED_FIFO", "WEFTLARK_GUEST_OK"]:
        if marker not in output:
            raise RuntimeError(f"guest did not report {marker}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--release", type=Path, default=ROOT / "target/release")
    parser.add_argument("--qemu", default="qemu-system-x86_64")
    parser.add_argument("--bios", type=Path)
    parser.add_argument("--roms", type=Path)
    with tempfile.TemporaryDirectory() as folder:
        run(parser.parse_args(), Path(folder))


if __name__ == "__main__":
    main()
