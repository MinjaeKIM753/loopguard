"""Run loopguard over public SWE-agent trajectories and count how often it stops.

Data: SWE-agent + GPT-4 on SWE-bench Lite (300 runs), from the public
swe-bench-submissions S3 bucket. Resolved flags come from
github.com/SWE-bench/experiments evaluation/lite/20240402_sweagent_gpt4/results/results.json.

    python eval/swe_agent.py TRAJ_DIR RESULTS_JSON [--out eval/swe_agent_gpt4.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from loopguard import Guard, Rules  # noqa: E402

ERROR_MARKS = (
    "Traceback (most recent call last)",
    "Your proposed edit has introduced new syntax error",
    "command not found",
    "No such file or directory",
    "Usage: ",
)


def to_calls(traj: dict) -> list[dict]:
    calls = []
    for s in traj["trajectory"]:
        action = (s.get("action") or "").strip()
        if not action:
            continue
        tool, _, rest = action.partition(" ")
        tool = tool.split("\n")[0]
        obs = s.get("observation") or ""
        calls.append({
            "tool": tool,
            "args": {"cmd": action[len(tool):].strip()},
            "result": obs,
            "error": any(m in obs for m in ERROR_MARKS),
        })
    return calls


def first_stop(calls: list[dict], rules: Rules) -> tuple[int | None, str | None]:
    g = Guard(rules)
    for i, c in enumerate(calls, 1):
        v = g.step(c["tool"], c["args"], c["result"], c["error"])
        if v.level == "stop":
            return i, v.rule
    return None, None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("traj_dir")
    ap.add_argument("results")
    ap.add_argument("--out")
    a = ap.parse_args()
    resolved = set(json.load(open(a.results))["resolved"])
    rules = Rules()
    rows = []
    for p in sorted(Path(a.traj_dir).glob("*.traj")):
        d = json.loads(p.read_text())
        calls = to_calls(d)
        at, rule = first_stop(calls, rules)
        rows.append({
            "id": p.stem, "resolved": p.stem in resolved,
            "exit": d["info"].get("exit_status"), "steps": len(calls),
            "stop_at": at, "rule": rule,
        })

    def share(xs):
        n = len(xs)
        k = sum(r["stop_at"] is not None for r in xs)
        return f"{k}/{n} ({k / n:.1%})" if n else "-"

    ok = [r for r in rows if r["resolved"]]
    bad = [r for r in rows if not r["resolved"]]
    budget = [r for r in rows if "cost" in (r["exit"] or "")]
    print("runs", len(rows))
    print("stopped, resolved runs   ", share(ok))
    print("stopped, unresolved runs ", share(bad))
    print("stopped, out-of-budget   ", share(budget))
    print("rules", Counter(r["rule"] for r in rows if r["rule"]))
    saved = [r["steps"] - r["stop_at"] for r in budget if r["stop_at"]]
    if saved:
        print("out-of-budget: steps cut", sum(saved), "of", sum(r["steps"] for r in budget))
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
