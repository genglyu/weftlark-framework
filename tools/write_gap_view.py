"""Package the verified five-unit traces, optionally with the shared fleet replay."""

import argparse
import hashlib
import json
from pathlib import Path

FIVE = "5cb5206c52013a34347e1e50b3d4fe75d38d1eec23f2f4234c310ec773ad93d8"
FLEET = "5c25f8beab2dc3e36c89897e616d9c2cdf0bab3bbd054972589ba66b02892445"
LABELS = [
    "工位 01 初查时失效",
    "初查漏过最多",
    "中途复查漏过最多",
    "写前重读漏过最多",
    "重读减少漏过最多",
    "写前 1 ns 失效",
    "不可撤回同刻失效",
    "写后 1 ns 失效",
    "失效与登记同拍",
    "不登记，有独立证据",
    "缺少监视报告",
    "仅重放初查时的报告",
]


def scenes(path, digest):
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"unrecognized trace {path}, check the input version")
    fleet = digest == FLEET
    start = 5_000_000_000 if fleet else 0
    for index, line in enumerate(raw.splitlines()):
        data = json.loads(line)
        loss = int(data["occurred_ns"]) - start
        registered = data["registered_ns"]
        lag = int(registered) - start - loss if registered else None
        units = {}
        for row in data["checks"]:
            if row["actual"] is not None:
                raise ValueError("unexpected actual receipt")
            job = row["job"]
            ident = job[4:6] if fleet else job.split(".")[-1]
            c = int(row["first_check_ns"])
            w = int(row["hypothetical_write_ns"])
            unit = units.setdefault(ident, dict(c=c - start, w=w - start, steps=[]))
            unit["steps"].append(
                dict(
                    b=int(row["last_block_ns"]) - start,
                    miss=row["directory_only_miss"],
                    access=row["access"],
                    health=row["health"],
                    decision=row["decision"],
                )
            )
        gap = w - c
        mode = {"old": "初查旧报告", "live": "即时互锁", "missing": "监视缺证"}[data["monitor"]]
        tag = LABELS[index] if fleet else f"{loss:,}"
        yield dict(tag=tag, loss=loss, lag=lag, units=units, gap=gap, mode=mode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("five", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fleet", type=Path)
    args = parser.parse_args()
    samples = {}
    if args.fleet:
        samples["64 工位共用时钟"] = list(scenes(args.fleet, FLEET))
    samples["5 工位合成样例"] = list(scenes(args.five, FIVE))
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    if template.count("<!--DATA-->") != 1:
        raise ValueError("missing data marker")
    records = json.dumps(samples, separators=(",", ":")).replace("<", "\\u003c")
    with args.output.open("x", encoding="utf-8") as f:
        f.write(template.replace("<!--DATA-->", records))
