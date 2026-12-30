# loopguard

<p align="center">
  <img src="header.png" alt="loopguard: stops an AI agent that keeps repeating the same tool calls. One stuck agent stopped at call 6 of 18." width="820">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.9%2B-3776ab" alt="python 3.9+">
  <img src="https://img.shields.io/badge/dependencies-0-brightgreen" alt="no dependencies">
  <img src="https://img.shields.io/badge/tested%20on-600%20SWE--agent%20runs-blue" alt="600 SWE-agent runs">
  <img src="https://img.shields.io/badge/license-MIT-lightgrey" alt="MIT">
</p>

<p align="center">Feed it each tool call your agent makes. It tells you when the agent starts going in circles, long before a step limit would.</p>

![One stuck support agent, 18 tool calls](timeline.png)

| | Stops at | Calls wasted |
|---|---|---|
| `max_steps=18` | call 18 | 12 |
| **loopguard** | **call 6** | **0** |

## Quick start

```bash
pip install git+https://github.com/MinjaeKIM753/loopguard
```

```python
from loopguard import Guard

guard = Guard()
for call in agent_tool_calls():
    v = guard.step(call.name, call.args, result=run(call))
    if v.level == "warn":
        add_to_prompt(f"Note: {v.reason}. Try something different.")
    if v.level == "stop":
        break
```

Or put `@guard.wrap` on a tool, and a looping call raises `LoopDetected` before it runs. On a saved transcript (plain list, Messages API or Chat Completions format): `loopguard run.json`.

## What it catches

| Rule | Fires when | Stops at |
|---|---|---|
| repeat | same tool, arguments and result, with nothing new in between | 3rd time |
| cycle | a run of 2–4 calls repeats, like open → click → back | 3 rounds |
| stall | results keep coming back that it has already seen | 6 in a row |
| errors | the same tool keeps failing | 4 in a row |

`warn` comes at about two thirds of each limit, so you can nudge the model before cutting it off.

## On real agent runs

600 public SWE-agent runs, replayed call by call. Stopping a **resolved** run is a false stop.

| | Resolved runs stopped | Runs that hit the cost limit, stopped |
|---|---|---|
| GPT-4 | 6 / 54 (11%) | 48 / 97 |
| Claude 3 Opus | 0 / 35 (0%) | 34 / 167 |

The first version stopped half of GPT-4's good runs, because coding agents rerun `python reproduce.py` after every edit. Now a repeat counts only when the result is also the same. Script and per-run output: [`eval/`](eval).

<details>
<summary>Limits</summary>

- Whitespace, case and keys like `request_id`, `timestamp`, `nonce` are ignored. Change `Rules.ignore_keys` for your tools.
- `offset=0` and `offset=100` are different calls, so paging isn't a loop.
- Reworded calls are matched by word overlap (≥ 0.85), not embeddings. Paraphrases with new words get through.
- Without results, only repeat and cycle run, judged by arguments alone.
- A stuck agent sometimes recovers on its own. If yours is good at that, treat `stop` as "change course", not "kill the run".
</details>

## Next

- [ ] browser and support agents, not only coding
- [ ] hooks for LangGraph and the OpenAI Agents SDK
- [ ] optional embedding similarity for paraphrased calls

MIT
