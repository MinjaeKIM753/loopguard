from __future__ import annotations

import argparse
import json
import sys

from .adapters import detect
from .guard import Rules, scan


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="loopguard", description="Find where an agent run started going in circles.")
    p.add_argument("trace", help="JSON or JSONL file: a call list, or an Anthropic / OpenAI transcript ('-' for stdin)")
    d = Rules()
    p.add_argument("--repeat", type=int, default=d.repeat)
    p.add_argument("--stall", type=int, default=d.stall)
    p.add_argument("--errors", type=int, default=d.errors)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    raw = sys.stdin.read() if a.trace == "-" else open(a.trace, encoding="utf-8").read()
    try:
        data = json.loads(raw)
    except ValueError:
        data = [json.loads(line) for line in raw.splitlines() if line.strip()]
    calls = detect(data)
    verdicts = scan(calls, Rules(repeat=a.repeat, stall=a.stall, errors=a.errors))

    first_stop = next((v for v in verdicts if v.level == "stop"), None)
    if a.json:
        print(json.dumps({
            "calls": len(calls),
            "first_stop": first_stop.__dict__ if first_stop else None,
            "wasted_calls": len(calls) - first_stop.step if first_stop else 0,
            "verdicts": [v.__dict__ for v in verdicts],
        }, ensure_ascii=False))
    else:
        for c, v in zip(calls, verdicts):
            mark = {"ok": "  ", "warn": "? ", "stop": "!!"}[v.level]
            note = f"  {v.rule}: {v.reason}" if v.level != "ok" else ""
            print(f"{mark} {v.step:>3}  {c['tool']}{note}")
        if first_stop:
            print(f"\nstop at call {first_stop.step} of {len(calls)} ({len(calls) - first_stop.step} calls after it)")
        else:
            print(f"\nno loop in {len(calls)} calls")
    return 1 if first_stop else 0


if __name__ == "__main__":
    sys.exit(main())
