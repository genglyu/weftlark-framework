"""Optional author-side packer. Runs only in the editable workspace.

Print one self-contained message on stdout. Explicit names keep scratch
files, sensor data and unrelated tools out of the submission.
"""

import argparse
import base64
import hashlib
import json
import re
import sys
from pathlib import Path


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pack(root, *, tools=(), knowledge=()):
    """Copy only the nominated blobs. A receiver must independently check all of them."""
    root = Path(root)
    offer = json.loads((root / "offer.json").read_bytes())
    blobs = {}

    def artifact(folder, name):
        if name in (".", "..") or re.fullmatch("[A-Za-z0-9_.-]+", name) is None:
            raise ValueError("invalid name")
        directory = root / folder
        path = directory / name
        if directory.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError("expected a regular file")
        data = path.read_bytes()
        key = hashlib.sha256(data).hexdigest()
        blobs[key] = base64.b64encode(data).decode("ascii")
        return key

    proposal = dict(
        authoring="1",
        offer=hashlib.sha256(encode(offer)).hexdigest(),
        format=offer["format"],
        payload=artifact("skills", "candidate"),
        tools={name: artifact("tools", name) for name in tools},
        knowledge={name: artifact("knowledge", name) for name in knowledge},
    )
    return encode(dict(proposal=proposal, blobs=[blobs[k] for k in sorted(blobs)]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", action="append", default=[], help="file under tools/")
    parser.add_argument("--note", action="append", default=[], help="file under knowledge/")
    args = parser.parse_args()
    sys.stdout.buffer.write(pack(Path.cwd(), tools=args.tool, knowledge=args.note) + b"\n")
