# loopguard

<p align="center">
  <img src="header.png" alt="loopguard" width="640">
</p>

<p align="center">You feed it each tool call your agent makes. It tells you when the agent has started going in circles.</p>

## What it is

| You bring | You get back |
|---|---|
| The tool name and its arguments | `ok`, `warn` or `stop` |
| The result, when you have it | Which rule fired and why |
| Or a finished transcript (Anthropic or OpenAI format) | The call where the loop began |

No dependencies. Works with any agent loop, framework or none.

## Why it matters

A step limit only stops an agent after it has spent the whole budget. Most stuck runs give themselves away much earlier.

![One stuck support agent, 18 tool calls](timeline.png)

| | Stops at | Calls wasted |
|---|---|---|
| `max_steps=18` | call 18 | 12 |
| loopguard, default rules | call 6 | 0 |

## What it looks for

| Rule | Fires when | Default |
|---|---|---|
| repeat | same tool, same arguments, same result, and nothing new happened in between. Reworded text counts too (word overlap ≥ 0.85) | 3rd time |
| cycle | a run of 2 to 4 calls repeats, like open → click → back | 3 rounds |
| stall | calls keep returning results it has already seen | 6 in a row |
| errors | the same tool keeps failing | 4 in a row |
| max_steps | plain step limit, off by default | off |

`warn` comes at about two thirds of each limit, so you can nudge the model ("you already tried that") before you cut it off.

## The limits

| | |
|---|---|
| Arguments | whitespace and case are ignored, and so are `id`, `request_id`, `timestamp`, `nonce`. Change `Rules.ignore_keys` for your tools |
| Numbers | `offset=0` and `offset=100` are different calls. Paging through a file is not a loop |
| Reworded queries | plain word overlap, no embeddings. Paraphrases with new words get through |
| Results | stall and errors need results. Without them repeat and cycle judge by arguments only, which is stricter |

## On real agent runs

600 public SWE-agent runs on SWE-bench Lite (GPT-4 and Claude 3 Opus, 300 each), replayed call by call. A run that was **resolved** and still got stopped is a false stop. A run that hit the **cost limit** is one that most likely went in circles.

| | Resolved runs stopped | Cost-limit runs stopped | Calls cut from cost-limit runs |
|---|---|---|---|
| GPT-4, first version | 27 / 54 (50%) | 94 / 97 | 1859 / 3170 |
| GPT-4, now | 6 / 54 (11%) | 48 / 97 | 724 / 3170 |
| Claude 3 Opus, now | 0 / 35 (0%) | 34 / 167 | 263 / 3330 |

The first version stopped half of the good runs. A coding agent runs `python reproduce.py` after every edit and calls `scroll_down` with no arguments over and over, and the old repeat rule counted those as loops. Now a repeat only counts when the result is also the same and nothing new came back in between.

The 6 GPT-4 runs still stopped mostly sent the same broken edit 3 to 4 times in a row and got the same syntax error each time. That is a real loop. The agent got out of it on its own, which loopguard can't know in advance, so treat `stop` as "ask the model to change course" rather than "kill the run" if your agent is good at recovering.

Script and per-run output: [`eval/`](eval). Trajectories come from the public `swe-bench-submissions` S3 bucket; resolved flags from [SWE-bench/experiments](https://github.com/SWE-bench/experiments).

## Install and run

```bash
pip install git+https://github.com/MinjaeKIM753/loopguard
```

Inside your loop:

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

Or on the tool itself. A call that would trip `repeat` or `cycle` is blocked before it runs:

```python
@guard.wrap
def search(q: str): ...

search("x"); search("x")
search("x")          # raises LoopDetected, search() never runs
```

On a saved transcript:

```bash
$ loopguard examples/stuck_agent.json
     1  search_docs
     2  read_doc
     3  search_docs
?    4  read_doc  repeat: read_doc called 2x with the same arguments and result
     5  search_docs
!!   6  read_doc  repeat: read_doc called 3x with the same arguments and result
...
stop at call 6 of 18 (12 calls after it)
```

The file can be a plain list of `{"tool", "args", "result"}`, a Messages API transcript with `tool_use` blocks, or a Chat Completions transcript with `tool_calls`. `--json` for machine output.

## Next

- [x] run it over public agent traces (SWE-agent, 600 runs)
- [ ] more agent types: browser and support agents, not only coding
- [ ] hooks for LangGraph and the OpenAI Agents SDK
- [ ] optional embedding similarity for paraphrased calls

## 한국어

에이전트가 같은 도구를 같은 인자로 반복하거나, 몇 단계를 돌고 돌거나, 새 결과 없이 헛도는 순간을 실행 중에 잡아냅니다. 단계 수 제한보다 훨씬 이른 시점에 멈출 수 있고, 공개된 SWE-agent 실행 600개로 확인했을 때 성공한 실행을 잘못 멈추는 비율은 GPT-4 11%, Claude 3 Opus 0%입니다. 저장된 대화 기록(Anthropic, OpenAI 형식)도 그대로 분석합니다.

MIT.
