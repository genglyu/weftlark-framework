"""Pinned, read-only source checks for the visibility archive."""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
from contextlib import contextmanager

from ..assistance.archive import FILES, canonical, digest

MANIFEST = "82f7240f854a957c9d801db722e9861c28d4204b7cd360310ceca91050233d0d"
SOURCES = """
inputs/baseline.txt logs/sources.log logs/guard-formal-build.log inputs/catalog/cell/one-round/manifest.json
inputs/alternate.json inputs/lost.json inputs/mask.json inputs/guard.json inputs/eager.json inputs/portal.json
tools/alternate.py tools/alternate_survey.py tools/mask.py tools/plate.py tools/lost.py
tools/guards.py tools/eager_cell.py tools/portal.py tools/fix.py
src/ws/scripts/field_region_lab/camera.py data/site/catalog/index.json
src/ws/scripts/field_region_lab/laser.py src/ws/scripts/field_region_lab/fixture.json
src/ws/scripts/field_tile_profile.json data/site/catalog/maps/cnc1.json
data/site/world.json data/site/panels.json data/loss-alternate/results.jsonl
data/loss-plate-seeds/outcomes.jsonl data/loss-plate-repeat/outcomes.jsonl
data/eager/records.jsonl data/eager-cell/runs.json.gz
data/guard-final/decisions.jsonl data/guard-final/raw.jsonl.gz data/guard-final/evidence.json.gz
""".split()


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify(root):
    index = root / "SHA256SUMS"
    if checksum(index) != MANIFEST:
        raise ValueError("Unexpected SLAM archive index")
    names = set(SOURCES + FILES)
    for path in ("loss-alternate", "loss-plate-seeds", "loss-plate-repeat"):
        names.update(
            str(p.relative_to(root))
            for p in (root / "data" / path / "traces").glob("*.json.gz")
        )
    signatures = {}
    with index.open() as f:
        for row in f:
            expected, k = row.rstrip().split("  ", 1)
            if k in names:
                if checksum(root / k) != expected:
                    raise ValueError(f"Changed file {k}")
                signatures[k] = expected
    assert signatures.keys() == names and len(names) == len(SOURCES) + len(FILES) + 384
    slam, framework, protocol = (root / "inputs/baseline.txt").read_text().splitlines()[:3]
    sources = {
        line.split()[0]: line.split()[1]
        for line in (root / "logs/sources.log").read_text().splitlines()
        if " verified " in line
    }
    reviewed = (
        (root / "logs/sources.log")
        .read_text()
        .split("reviewed protocol ", 1)[1]
        .splitlines()[0]
    )
    assert sources["ws"] == slam and sources["weftlark"] == framework
    assert "/src/reviewed/" in (root / "logs/guard-formal-build.log").read_text()
    return dict(
        index=MANIFEST,
        files=len(names),
        subset=digest(signatures),
        slam=slam,
        wire=dict(framework=framework, protocol=protocol),
        guard_final=dict(framework=sources["reviewed"], protocol=reviewed),
    )


def document(path):
    return json.loads(path.read_bytes())


class Review:
    def __init__(self, call):
        self.call = call
        self.count = 0
        self.sha = hashlib.sha256()

    def check(self, packet, expected):
        actual = self.call(packet)
        assert canonical(actual) == canonical(expected), (self.count, actual, expected)
        self.sha.update(canonical(packet) + b"\n")
        self.count += 1

    def summary(self):
        return dict(records=self.count, input_sha256=self.sha.hexdigest())


def entries(path):
    """Stream the top-level entries of the archive's compact arrays and maps."""
    decoder = json.JSONDecoder()
    with gzip.open(path, "rt", encoding="utf-8") as file:
        opening = file.read(1)
        assert opening in ("[", "{")
        buf = file.read(65536)
        while buf and buf[0] not in "]}":
            try:
                if opening == "{":
                    key, pos = decoder.raw_decode(buf)
                    assert buf[pos] == ":"
                    row, end = decoder.raw_decode(buf, pos + 1)
                else:
                    key = None
                    row, end = decoder.raw_decode(buf)
            except json.JSONDecodeError:
                extra = file.read(65536)
                if not extra:
                    raise
                buf += extra
                continue
            yield key, row
            buf = buf[end:]
            if len(buf) < 4096:
                buf += file.read(65536)
            if buf.startswith(","):
                buf = buf[1:]
        assert buf.strip() == ("}" if opening == "{" else "]")


@contextmanager
def cli(*command):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:

        def call(packet):
            proc.stdin.write(canonical(packet) + b"\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())

        yield call
        proc.stdin.close()
        assert not proc.stdout.read() and proc.wait(timeout=30) == 0
