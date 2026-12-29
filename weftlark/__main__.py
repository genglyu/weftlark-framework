"""Run a deterministic Weftlark episode locally."""

import argparse
import json

from .demo import episode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resource", choices=("hand", "base", "both"), nargs="?", default="both")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--summary", action="store_true", help="summarize the observed episode")
    mode.add_argument("--jsonl", action="store_true", help="emit one JSON event per line")
    args = parser.parse_args()
    resources = ("hand", "base") if args.resource == "both" else (args.resource,)
    for resource in resources:
        run = episode(resource)
        if args.summary:
            print(json.dumps(run.summary(), allow_nan=False))
            continue
        for decision in run.decisions:
            event = decision.trace_row()
            if args.jsonl:
                print(json.dumps(event, allow_nan=False))
                continue
            if event["status"] == "candidate":
                c = event["candidate"]
                detail = " ".join(f"{x: .4f}" for x in c["values"])
                if any(c["limited"]):
                    detail += "  limited"
            else:
                detail = event["reason"]
            print(
                f"{resource} {event['now_ns'] // 1_000_000:3d} ms  {event['status']:9s}  {detail}"
            )


if __name__ == "__main__":
    main()
