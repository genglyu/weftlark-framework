"""Probe local Pi RPC and dsh ACP initialization without sending a model prompt."""
import argparse
import json
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import time


def probe(executable, backend, root, timeout):
    home = root / "home"
    work = root / "work"
    dirs = [home, work, *(root / name for name in
                          ("config", "cache", "data", "state", "tmp", "agent", "sessions", "dsh"))]
    for directory in dirs:
        directory.mkdir(parents=True)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_STATE_HOME": str(root / "state"),
        "TMPDIR": str(root / "tmp"),
        "PI_CODING_AGENT_DIR": str(root / "agent"),
        "PI_CODING_AGENT_SESSION_DIR": str(root / "sessions"),
        "DSH_HOME": str(root / "dsh"),
    }
    if backend == "pi":
        args = [executable, "--mode", "rpc", "--no-session", "--no-extensions",
                "--no-skills", "--no-tools"]
        request = {"id": "probe", "type": "get_state"}
    else:
        args = [executable, "--profile", "acp"]
        request = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": 1, "clientCapabilities": {},
                              "clientInfo": {"name": "local-probe", "version": "1"}}}
    start = time.monotonic_ns()
    process = subprocess.Popen(args, cwd=work, env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               start_new_session=True)
    try:
        process.stdin.write((json.dumps(request) + "\n").encode())
        process.stdin.flush()
        deadline = time.monotonic() + timeout
        buffer = b""
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while b"\n" not in buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError("response timeout")
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise ValueError("stdout closed before response")
                buffer += chunk
                if len(buffer) > 1_048_576:
                    raise ValueError("response too large")
        elapsed = time.monotonic_ns() - start
        response = json.loads(buffer.split(b"\n", 1)[0])
        if not isinstance(response, dict):
            raise ValueError("invalid handshake response")
        if backend == "pi":
            if (response.get("id") != request["id"] or response.get("type") != "response"
                    or response.get("command") != "get_state" or response.get("success") is not True):
                raise ValueError("uncorrelated or unsuccessful Pi response")
            data = response["data"]
            if not isinstance(data, dict) or type(data.get("isStreaming")) is not bool:
                raise ValueError("invalid Pi state")
            capabilities = {"state_fields": sorted(k for k in data if k != "sessionId"),
                            "isStreaming": data.get("isStreaming"),
                            "messageCount": data.get("messageCount"),
                            "autoCompactionEnabled": data.get("autoCompactionEnabled")}
        else:
            if (response.get("jsonrpc") != "2.0" or type(response.get("id")) is not int
                    or response["id"] != request["id"]
                    or "error" in response or "result" not in response):
                raise ValueError("uncorrelated or unsuccessful ACP response")
            result = response["result"]
            if (not isinstance(result, dict) or type(result.get("protocolVersion")) is not int
                    or result["protocolVersion"] != 1 or not isinstance(result.get("agentCapabilities"), dict)):
                raise ValueError("unsupported ACP handshake")
            capabilities = {k: result.get(k) for k in
                            ("protocolVersion", "agentInfo", "agentCapabilities")}
        return {"ok": True, "startup_to_reply_ns": elapsed, "capabilities": capabilities}
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        # Also clean up descendants if the launcher already exited.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pi", required=True)
    parser.add_argument("--dsh", required=True)
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be positive")
    for path in (args.pi, args.dsh):
        if not os.path.isabs(path) or not os.access(path, os.X_OK) or not Path(path).is_file():
            parser.error("executable paths must be absolute executable files")
    results = {}
    with tempfile.TemporaryDirectory(prefix="handshake-", dir=Path.cwd()) as tmp:
        for backend in ("pi", "dsh"):
            results[backend] = []
            for repeat in range(3):
                try:
                    row = probe(getattr(args, backend), backend, Path(tmp) / f"{backend}-{repeat}",
                                args.timeout)
                except (OSError, ValueError, TimeoutError, KeyError) as error:
                    row = {"ok": False, "error": type(error).__name__}
                results[backend].append(row)
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(row["ok"] for rows in results.values() for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
