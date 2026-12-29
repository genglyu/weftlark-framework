"""Lockstep, one-request-at-a-time transports for the offline bench."""

import json
import os
import select
import subprocess
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path

from .mechanics import State

IMAGE = "nvcr.io/nvidia/isaac-sim:6.3.0"


class Lines:
    """Use a deadline even during Kit startup. Keep startup logs out of the protocol."""

    def __init__(self, command, prefix=b"", log=None):
        self.prefix = prefix
        self.buffer = bytearray()
        self.tail = deque(maxlen=10)
        self.errors = []
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        self.log = log.open("wb") if log else None

    def _diagnostic(self, line):
        if self.log:
            self.log.write(line + b"\n")
        self.tail.append(line)
        if b"[Error]" in line or b"Traceback (most recent call last)" in line:
            self.errors.append(line)

    def read(self, seconds=10):
        end = time.monotonic() + seconds
        while True:
            limit = self.buffer.find(b"\n")
            if limit < 0:
                timeout = end - time.monotonic()
                if timeout <= 0 or not select.select([self.proc.stdout], [], [], timeout)[0]:
                    raise TimeoutError(f"simulation worker stalled {list(self.tail)}")
                data = os.read(self.proc.stdout.fileno(), 65536)
                if not data:
                    raise RuntimeError(f"simulation worker exited {list(self.tail)}")
                self.buffer.extend(data)
                continue
            line = bytes(self.buffer[:limit])
            del self.buffer[: limit + 1]
            if not line.startswith(self.prefix):
                self._diagnostic(line)
                continue
            if self.errors:
                raise RuntimeError(self.errors[:3])
            return json.loads(line[len(self.prefix) :])

    def request(self, message):
        raw = json.dumps(message, allow_nan=False, separators=(",", ":"))
        self.proc.stdin.write(raw.encode() + b"\n")
        self.proc.stdin.flush()
        return self.read()

    def close(self):
        try:
            try:
                output, _ = self.proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.communicate()
                raise
            for line in (bytes(self.buffer) + output).splitlines():
                self._diagnostic(line)
            if self.proc.returncode or self.errors:
                raise RuntimeError((self.proc.returncode, self.errors[:3], list(self.tail)))
        finally:
            if self.log:
                self.log.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


class PhysX:
    """Kit and PhysX from an existing, offline Isaac Sim installation. One process per batch."""

    def __init__(self, log):
        if (
            os.environ.get("ACCEPT_EULA") != "Y"
            or os.environ.get("OMNI_KIT_ACCEPT_EULA") != "YES"
        ):
            raise RuntimeError("Use a licensed, previously configured Isaac Sim environment")
        self.image_id = subprocess.check_output(
            ["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"], text=True
        ).strip()
        src = Path(__file__).resolve().parent
        self.command = [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network",
            "none",
            "-i",
            "--shm-size=512m",
            "--cpus=4",
            "--memory=6g",
            "--gpus",
            "device=0",
            "-e",
            "NVIDIA_DRIVER_CAPABILITIES=compute,utility",
            "-e",
            "ACCEPT_EULA",
            "-e",
            "OMNI_KIT_ACCEPT_EULA",
            "-e",
            "PRIVACY_CONSENT=N",
            "-e",
            "OMNI_CLIENT_DISABLE_HUB=1",
            "-e",
            "OMP_NUM_THREADS=1",
            "-e",
            "OPENBLAS_NUM_THREADS=1",
            "-e",
            "PYTHONUNBUFFERED=1",
            "-v",
            f"{src}:/bench:ro",
            "--entrypoint",
            "./python.sh",
            self.image_id,
            "--no-ros-env",
            "/bench/physx_worker.py",
        ]
        self.log = log
        self.number = 0

    def __enter__(self):
        self.io = Lines(self.command, prefix=b"WF-RAIL ", log=self.log)
        try:
            self.version = self.io.read(120)["version"]
        except BaseException:
            self.io.close()
            raise
        return self

    def __exit__(self, *args):
        self.io.close()

    def _query(self, **message):
        self.number += 1
        response = self.io.request(dict(id=self.number, **message))
        if response["id"] != self.number:
            raise ValueError("out of order PhysX response")
        return response

    def reset(self, fixture):
        return State(*self._query(reset=asdict(fixture))["state"]).checked()

    def reset_cart(self, step_ms, initial):
        if step_ms not in (1, 2):
            raise ValueError("unsupported cart physics step")
        return self._query(cart=dict(step_ms=step_ms, initial=initial))["state"]

    def cart_tick(self, force_mn):
        return self._query(force_mn=force_mn)["states"]

    def advance(self, target_um):
        return State(*self._query(advance=target_um)["state"]).checked()

    def advance_many(self, targets_um):
        """Batch a precomputed prediction only. Execution remains one gate write per step."""
        states = self._query(predict=targets_um)["states"]
        if len(states) != len(targets_um):
            raise ValueError("incomplete prediction")
        return [State(*s).checked() for s in states]
