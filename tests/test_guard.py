import pytest

from loopguard import Guard, LoopDetected, Rules, from_anthropic, from_openai, scan


def test_exact_repeat_stops_on_third():
    g = Guard()
    assert g.step("search", {"q": "seoul weather"}).level == "ok"
    assert g.step("search", {"q": "Seoul  Weather"}).level == "warn"   # normalised
    v = g.step("search", {"q": "seoul weather"})
    assert v.level == "stop" and v.rule == "repeat"


def test_reworded_query_counts_as_repeat():
    g = Guard(Rules(similar=0.6))
    g.step("search", {"q": "latest claude model pricing"})
    g.step("search", {"q": "claude model pricing latest 2026"})
    assert g.step("search", {"q": "pricing of latest claude model"}).level == "stop"


def test_different_numbers_are_not_repeats():
    g = Guard()
    for off in range(0, 1000, 100):
        assert g.step("read_file", {"path": "big.log", "offset": off}, result=f"chunk {off}").level == "ok"


def test_ignored_keys():
    g = Guard()
    for i in range(2):
        g.step("fetch", {"url": "https://x.com", "request_id": i})
    assert g.step("fetch", {"url": "https://x.com", "request_id": 9}).rule == "repeat"


def test_cycle_detected():
    g = Guard(Rules(repeat=99))
    seq = ["open", "click", "back"] * 3
    verdicts = [g.step(t, {"n": t}) for t in seq]
    assert verdicts[-1].rule == "cycle"
    assert all(v.level != "stop" for v in verdicts[:-1])


def test_stall_when_nothing_new():
    g = Guard(Rules(repeat=99, stall=4))
    g.step("list", {"page": 0}, result=["a"])
    out = [g.step("list", {"page": p}, result=["a"]) for p in range(1, 5)]
    assert out[-1].rule == "stall" and out[-1].level == "stop"


def test_error_streak_resets_on_success():
    g = Guard(Rules(repeat=99))
    g.step("db", {"q": 1}, "timeout", error=True)
    g.step("db", {"q": 2}, "timeout", error=True)
    g.step("db", {"q": 3}, "rows")
    g.step("db", {"q": 4}, "timeout", error=True)
    g.step("db", {"q": 5}, "timeout", error=True)
    assert g.step("db", {"q": 6}, "timeout", error=True).rule == "errors"


def test_max_steps():
    g = Guard(Rules(max_steps=3))
    g.step("a", 1); g.step("b", 2)
    assert g.step("c", 3).rule == "max_steps"


def test_wrap_blocks_before_running():
    g = Guard()
    ran = []

    @g.wrap
    def search(q):
        ran.append(q)
        return f"results for {q}"

    search("y"); search("x"); search("x")   # x twice, same answer: warn only
    with pytest.raises(LoopDetected) as e:
        search("x")
    assert e.value.verdict.rule == "repeat"
    assert ran == ["y", "x", "x"]


def test_raise_on_stop():
    g = Guard(raise_on_stop=True)
    g.step("t", 1); g.step("t", 1)
    with pytest.raises(LoopDetected):
        g.step("t", 1)


def test_record_result_later():
    g = Guard(Rules(repeat=99, stall=2))
    g.step("ls", {"d": 1}); g.record_result(["x"])
    g.step("ls", {"d": 2}); g.record_result(["x"])
    g.step("ls", {"d": 3})
    assert g.record_result(["x"]).rule == "stall"


def test_anthropic_transcript():
    msgs = []
    for i in range(3):
        msgs.append({"role": "assistant", "content": [
            {"type": "text", "text": "let me look"},
            {"type": "tool_use", "id": f"t{i}", "name": "grep", "input": {"pattern": "TODO"}}]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": [{"type": "text", "text": "3 hits"}]}]})
    calls = from_anthropic(msgs)
    assert len(calls) == 3 and calls[0]["result"] == "3 hits"
    assert scan(calls)[-1].level == "stop"


def test_openai_transcript():
    msgs = [{"role": "user", "content": "hi"}]
    for i in range(3):
        msgs.append({"role": "assistant", "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "get", "arguments": '{"id": 7}'}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "nope"})
    calls = from_openai(msgs)
    assert calls[1]["args"] == {"id": 7}
    assert scan(calls)[-1].rule == "repeat"


def test_no_false_alarm_on_normal_run():
    trace = [
        ("search", {"q": "flights icn to hkg"}, "list A"),
        ("open", {"url": "a.com/1"}, "page 1"),
        ("open", {"url": "a.com/2"}, "page 2"),
        ("search", {"q": "hkg hotels near central"}, "list B"),
        ("open", {"url": "b.com/9"}, "page 9"),
        ("book", {"id": 9}, "ok"),
    ]
    g = Guard()
    assert all(g.step(t, a, r).level == "ok" for t, a, r in trace)


def test_same_call_with_new_output_is_not_a_repeat():
    # Re-running a test after each edit, or scrolling a file
    g = Guard()
    for i in range(6):
        assert g.step("scroll_down", None, f"lines {i*100}-{i*100+99}").level != "stop"
    for i in range(4):
        g.step("edit", {"line": i}, f"file now v{i}")
        assert g.step("python", "repro.py", "still broken").level != "stop"


def test_same_call_same_output_stops():
    g = Guard()
    g.step("edit", "10:10 bad", "syntax error")
    g.step("edit", "10:10 bad", "syntax error")
    assert g.step("edit", "10:10 bad", "syntax error").rule == "repeat"


def test_change_in_between_resets_repeat():
    g = Guard()
    g.step("python", "t.py", "fail")
    g.step("python", "t.py", "fail")
    g.step("edit", "fix", "file changed")
    assert g.step("python", "t.py", "fail").level != "stop"


def test_id_argument_is_not_ignored():
    g = Guard()
    for i in range(5):
        assert g.step("get_issue", {"id": i}).level != "stop"


def test_cli_defaults_follow_rules():
    from loopguard.cli import main
    import json, tempfile, os
    calls = [{"tool": "t", "args": {"n": i}, "result": "x", "error": True} for i in range(3)]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(calls, f)
    try:
        assert main([f.name]) == 0  # 3 failures: under the default of 4
    finally:
        os.unlink(f.name)
