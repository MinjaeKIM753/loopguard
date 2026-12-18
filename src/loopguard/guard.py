from __future__ import annotations

import functools
import hashlib
import json
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Literal

Level = Literal["ok", "warn", "stop"]
_RANK = {"ok": 0, "warn": 1, "stop": 2}


class LoopDetected(RuntimeError):
    def __init__(self, verdict: "Verdict") -> None:
        super().__init__(verdict.reason)
        self.verdict = verdict


@dataclass
class Call:
    tool: str
    args: Any = None
    result: Any = None
    error: bool = False
    key: str = ""
    words: frozenset[str] = frozenset()
    result_key: str | None = None
    novel: bool = False


@dataclass
class Verdict:
    level: Level
    rule: str | None = None
    reason: str = ""
    step: int = 0

    def __bool__(self) -> bool:  # truthy when something is wrong
        return self.level != "ok"


@dataclass
class Rules:
    repeat: int = 3
    """Same tool with the same args this many times inside the window -> stop."""
    similar: float = 0.85
    """Word overlap (Jaccard) at which two calls of the same tool count as the same. 1.0 turns it off."""
    cycle_max_period: int = 4
    cycle_reps: int = 3
    """A run of 2..cycle_max_period calls repeated cycle_reps times -> stop."""
    stall: int = 6
    """This many calls in a row that return nothing new -> stop."""
    errors: int = 4
    """The same tool failing this many times in a row -> stop."""
    max_steps: int | None = None
    window: int = 30
    warn_at: float = 0.67
    """Warn when a counter reaches this share of its limit."""
    ignore_keys: tuple[str, ...] = ("request_id", "timestamp", "nonce", "id")


def _norm(obj: Any, ignore: tuple[str, ...]) -> Any:
    if isinstance(obj, dict):
        return {k: _norm(v, ignore) for k, v in sorted(obj.items()) if k not in ignore}
    if isinstance(obj, (list, tuple)):
        return [_norm(v, ignore) for v in obj]
    if isinstance(obj, str):
        return " ".join(obj.split()).lower()
    if isinstance(obj, float):
        return round(obj, 6)
    return obj


def _digest(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


_WORD = re.compile(r"\w+", re.UNICODE)


def _words(obj: Any) -> frozenset[str]:
    """Words in the argument values only. Keys are the same on every call and would inflate overlap.
    Numbers stay whole tokens, so offset=0 and offset=100 never look alike."""
    out: set[str] = set()

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            out.update(_WORD.findall(o.lower()))
        elif o is not None:
            out.add(f"#{o}")

    walk(obj)
    return frozenset(out)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


class Guard:
    """Watches a stream of tool calls and says when an agent is going in circles.

    >>> g = Guard()
    >>> g.step("search", {"q": "weather seoul"})
    """

    def __init__(self, rules: Rules | None = None, raise_on_stop: bool = False) -> None:
        self.rules = rules or Rules()
        self.raise_on_stop = raise_on_stop
        self.history: deque[Call] = deque(maxlen=self.rules.window)
        self.steps = 0
        self._stall = 0
        self._seen_results: set[str] = set()
        self._err_tool: str | None = None
        self._err_count = 0
        self.verdicts: list[Verdict] = []

    def reset(self) -> None:
        self.__init__(self.rules, self.raise_on_stop)

    # ------------------------------------------------------------------
    def step(self, tool: str, args: Any = None, result: Any = None, error: bool = False) -> Verdict:
        """Record one tool call (with its result if you have it) and judge the run so far."""
        r = self.rules
        norm = _norm(args, r.ignore_keys)
        call = Call(tool, args, result, error, key=_digest([tool, norm]), words=_words(norm))
        if result is not None or error:
            call.result_key = _digest(["err" if error else "ok", _norm(result, r.ignore_keys)])
        self.steps += 1
        self.history.append(call)

        found: list[Verdict] = []
        found.append(self._check_repeat(call))
        found.append(self._check_cycle())
        found.append(self._check_stall(call))
        found.append(self._check_errors(call))
        if r.max_steps is not None:
            found.append(self._limit("max_steps", self.steps, r.max_steps, f"{self.steps} steps"))

        worst = max(found, key=lambda v: _RANK[v.level])
        worst.step = self.steps
        self.verdicts.append(worst)
        if worst.level == "stop" and self.raise_on_stop:
            raise LoopDetected(worst)
        return worst

    def record_result(self, result: Any = None, error: bool = False) -> Verdict:
        """Attach a result to the last call when results arrive later than calls."""
        if not self.history:
            return Verdict("ok")
        last = self.history.pop()
        self.steps -= 1
        self.verdicts.pop() if self.verdicts else None
        return self.step(last.tool, last.args, result, error)

    # ------------------------------------------------------------------
    def _limit(self, rule: str, count: int, limit: int, what: str) -> Verdict:
        if count >= limit:
            return Verdict("stop", rule, what)
        if count >= max(2, round(limit * self.rules.warn_at)):
            return Verdict("warn", rule, what)
        return Verdict("ok")

    def _check_repeat(self, call: Call) -> Verdict:
        # Same call is only a repeat if it also got the same answer. Re-running a
        # test after an edit, or scrolling a file, gives new output each time and
        # is progress. Without a result yet (wrap() checks before running), judge
        # by the answer the earlier matching calls got.
        r = self.rules
        # Anything that produced a never-seen result in between (an edit, a new
        # search) means the world changed, so older matches stop counting.
        hist = list(self.history)[:-1]
        start = max((i + 1 for i, p in enumerate(hist) if p.novel and p.key != call.key), default=0)
        matches = [
            past for past in hist[start:]
            if past.tool == call.tool and (
                past.key == call.key
                or (r.similar < 1.0 and _jaccard(past.words, call.words) >= r.similar)
            )
        ]
        ref = call.result_key if call.result_key is not None else (matches[-1].result_key if matches else None)
        same = 1 + sum(1 for m in matches if m.result_key is None or ref is None or m.result_key == ref)
        return self._limit("repeat", same, r.repeat, f"{call.tool} called {same}x with the same arguments and result")

    def _check_cycle(self) -> Verdict:
        r = self.rules
        keys = [c.key for c in self.history]
        for period in range(2, r.cycle_max_period + 1):
            span = period * r.cycle_reps
            if len(keys) < span:
                continue
            tail = keys[-span:]
            pattern = tail[:period]
            if len(set(pattern)) < 2:
                continue  # plain repeats are the repeat rule's job
            if all(tail[i] == pattern[i % period] for i in range(span)):
                tools = " -> ".join(c.tool for c in list(self.history)[-period:])
                return Verdict("stop", "cycle", f"{tools} repeated {r.cycle_reps}x")
        return Verdict("ok")

    def _check_stall(self, call: Call) -> Verdict:
        if call.result_key is None:
            return Verdict("ok")
        if call.result_key in self._seen_results:
            self._stall += 1
        else:
            self._seen_results.add(call.result_key)
            call.novel = True
            self._stall = 0
        return self._limit("stall", self._stall, self.rules.stall, f"{self._stall} calls in a row with nothing new")

    def _check_errors(self, call: Call) -> Verdict:
        if call.result_key is None:
            return Verdict("ok")
        if call.error and call.tool == self._err_tool:
            self._err_count += 1
        elif call.error:
            self._err_tool, self._err_count = call.tool, 1
        else:
            self._err_tool, self._err_count = None, 0
        if not call.error:
            return Verdict("ok")
        return self._limit("errors", self._err_count, self.rules.errors, f"{call.tool} failed {self._err_count}x in a row")

    # ------------------------------------------------------------------
    def wrap(self, fn: Callable | None = None, *, name: str | None = None):
        """Decorator for a tool function. Raises LoopDetected on stop, before or after the call."""

        def deco(f: Callable) -> Callable:
            tool = name or f.__name__

            @functools.wraps(f)
            def inner(*args, **kwargs):
                call_args = {"args": list(args), **kwargs} if args else kwargs
                pre = self._peek(tool, call_args)
                if pre.level == "stop":
                    self.step(tool, call_args, {"blocked": pre.reason}, error=True)
                    raise LoopDetected(pre)
                try:
                    out = f(*args, **kwargs)
                except Exception as e:
                    v = self.step(tool, call_args, repr(e), error=True)
                    if v.level == "stop":
                        raise LoopDetected(v) from e
                    raise
                v = self.step(tool, call_args, out)
                if v.level == "stop":
                    raise LoopDetected(v)
                return out

            return inner

        return deco(fn) if fn is not None else deco

    def _peek(self, tool: str, args: Any) -> Verdict:
        """Would this call trip the repeat or cycle rule? Does not record it."""
        saved = (self.steps, self._stall, set(self._seen_results), self._err_tool, self._err_count, list(self.verdicts))
        snapshot = list(self.history)
        old_raise, self.raise_on_stop = self.raise_on_stop, False
        try:
            v = self.step(tool, args)
        finally:
            self.raise_on_stop = old_raise
            self.history.clear()
            self.history.extend(snapshot)
            (self.steps, self._stall, self._seen_results, self._err_tool, self._err_count, self.verdicts) = saved
        return v


def scan(calls: Iterable[dict], rules: Rules | None = None) -> list[Verdict]:
    """Judge a finished trace. Each item: {"tool", "args", "result"?, "error"?}."""
    g = Guard(rules)
    return [g.step(c["tool"], c.get("args"), c.get("result"), bool(c.get("error"))) for c in calls]
