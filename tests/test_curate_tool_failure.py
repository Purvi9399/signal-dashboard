"""A Claude Code tool call that fails arrives as PreToolUse + PostToolUseFailure (collector/
signal_claude_hooks.py writes both payloads to the RAW file unchanged). signal_curate must keep it
one observable, keep its identity, and mark it failed with only the error text the collector sent."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))

import signal_curate as C
import signal_metrics as SM

SID = "sess-1"


def _raw(tmp_path, payloads):
    d = tmp_path / "raw"
    d.mkdir()
    with open(d / "20261202-claude-RAW.jsonl", "w") as f:
        for i, p in enumerate(payloads):
            f.write(json.dumps({"received_at": f"2026-12-02T10:00:{i:02d}+00:00", "payload": p}) + "\n")
    loaded, raw = C.load_all([str(d)])
    recs, _, _ = C.curate(loaded)
    return recs, raw


def _bash(uid, cmd="python3 -m pytest -q"):
    return {"session_id": SID, "cwd": "/w", "tool_name": "Bash", "tool_use_id": uid,
            "tool_input": {"command": cmd}}


def _pair(uid, post, cmd="python3 -m pytest -q"):
    return [{**_bash(uid, cmd), "hook_event_name": "PreToolUse"}, {**_bash(uid, cmd), **post}]


FAIL = {"hook_event_name": "PostToolUseFailure", "error": "Exit code 1\n4 failed, 7 passed", "is_interrupt": False}
OK = {"hook_event_name": "PostToolUse",
      "tool_response": {"stdout": "11 passed", "stderr": "", "interrupted": False, "isImage": False}}


def _one(recs, uid):
    hit = [r for r in recs if r.get("tool_use_id") == uid]
    assert len(hit) == 1, "one observable per tool call, not one per payload"
    return hit[0]


def test_failed_call_is_marked_failed_with_the_collector_error(tmp_path):
    recs, _ = _raw(tmp_path, _pair("t1", FAIL))
    r = _one(recs, "t1")
    assert r["session_id"] == SID and r["tool_name"] == "Bash" and r["command"] == "python3 -m pytest -q"
    assert r["success"] is False and r["status"] == "error"
    assert r["error_type"] == "tool_failure"
    assert r["error_message"] == "Exit code 1\n4 failed, 7 passed"
    assert r.get("exit_code") is None                      # not sent by Claude Code; not parsed out of the text
    assert r.get("tool_interrupted") is False


def test_failure_without_error_text_invents_none(tmp_path):
    recs, _ = _raw(tmp_path, _pair("t2", {"hook_event_name": "PostToolUseFailure"}))
    r = _one(recs, "t2")
    assert r["success"] is False and r["error_type"] == "tool_failure"
    assert r.get("error_message") is None and r.get("tool_interrupted") is None


def test_interrupted_failure(tmp_path):
    recs, _ = _raw(tmp_path, _pair("t3", {"hook_event_name": "PostToolUseFailure", "error": "stopped",
                                          "is_interrupt": True}))
    r = _one(recs, "t3")
    assert r["success"] is False and r["tool_interrupted"] is True and r["error_type"] == "interrupted"


def test_successful_call_is_unchanged(tmp_path):
    recs, _ = _raw(tmp_path, _pair("t4", OK))
    r = _one(recs, "t4")
    assert r["success"] is True and r["status"] == "ok" and r["stdout"] == "11 passed"
    assert r.get("error_type") is None and r.get("error_message") is None


def test_failed_and_successful_calls_stay_distinct_and_counted_once(tmp_path):
    recs, raw = _raw(tmp_path, _pair("t5", FAIL) + _pair("t6", OK))
    assert len(raw) == 4
    assert [_one(recs, u)["success"] for u in ("t5", "t6")] == [False, True]
    ev, _ = SM.compute(recs, SM.load_config(), computed_at="2026-12-02T10:01:00+00:00")
    m = {e["metric_id"]: e for e in ev if e["session_id"] == SID}
    assert m["insights.failed"]["value"] == 1
    assert len(m["insights.failed"]["evidence_refs"]) == 1
    assert _one(recs, "t5")["observable_id"] in m["insights.failed"]["evidence_refs"][0]


def test_recovery_metrics_read_the_preserved_failure(tmp_path):
    recs, _ = _raw(tmp_path, _pair("t7", FAIL) + _pair("t8", OK))
    ev, _ = SM.compute(recs, SM.load_config(), computed_at="2026-12-02T10:01:00+00:00", catalogue=True)
    m = {e["metric_id"]: e for e in ev if e["session_id"] == SID}
    assert m["recovery_disruption_count"]["value"] == 1          # outcomes basis: reads success
    assert m["recovery_workflow_resumption_rate"]["value"] == 1.0
    # the "commands" basis needs exit_code, which Claude Code hooks do not send: these stay
    # MISSING_DATA rather than being fed a code parsed out of the error text
    for mid in ("recovery_failure_rate", "recovery_time", "insights.retry"):
        assert m[mid]["value"] in (None, 0) and m[mid]["state"] == "UNKNOWN", mid
