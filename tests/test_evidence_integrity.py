"""Block 2.1 evidence-integrity regression tests: operator identity and sensitivity classification.

Operator identity. A Claude Code hook payload names no user. The hook collector (signal_claude_hooks.py) holds a
*declared* operator from its own environment (SIGNAL_OPERATOR, else the OS USER). That value is configuration,
not attestation, so it is preserved with its source and provenance but never becomes the attributable
operator (operator_email / operator_username / operator_id), which every COP reads as "who acted".
Identity a source itself sends (Cursor's user_email, Claude Code OTel's user.email/user.account_id) stays
attributable, as before.

Sensitivity. The tier marks a sensitive *resource* (a path, a command target, a search) or an actual
credential *value*. Source code that merely mentions "token", "config" or "secret" is recorded as a content
mention that needs further evidence; it does not raise the tier by itself.
"""
import json
import os
import subprocess
import sys

COLLECTOR = os.path.join(os.path.dirname(__file__), "..", "collector")
sys.path.insert(0, COLLECTOR)

import signal_curate as C  # noqa: E402

SID = "sess-ei-1"
NO_OPERATOR = ("operator_email", "operator_username", "operator_id")


# ------------------------------------------------------------------ helpers

def _hook(payload, env):
    """Send one payload to the real hook collector, as Claude Code does (stdin)."""
    e = {k: v for k, v in os.environ.items() if k not in ("SIGNAL_OPERATOR", "USER")}
    e.update(env)
    subprocess.run([sys.executable, os.path.join(COLLECTOR, "signal_claude_hooks.py")],
                   input=json.dumps(payload), text=True, capture_output=True, env=e, check=True, timeout=60)


def _raw_lines(d):
    out = []
    for fn in sorted(os.listdir(d)):
        if fn.endswith("-claude-RAW.jsonl"):
            out += [json.loads(line) for line in open(os.path.join(d, fn)) if line.strip()]
    return out


def _curate_dir(d):
    loaded, _ = C.load_all([str(d)])
    recs, _, _ = C.curate(loaded)
    return recs


def _write_raw(tmp_path, recs):
    d = tmp_path / "raw"
    d.mkdir(exist_ok=True)
    with open(d / "20261202-claude-RAW.jsonl", "w") as f:
        for i, r in enumerate(recs):
            f.write(json.dumps({"received_at": f"2026-12-02T10:00:{i:02d}+00:00", **r}) + "\n")
    return d


def _tool(uid, tool, tin, event="PreToolUse"):
    return {"session_id": SID, "cwd": "/ws", "hook_event_name": event, "tool_name": tool,
            "tool_use_id": uid, "tool_input": tin}


def _extract(tool, tin):
    return C.extract_claude_hook(_tool("t", tool, tin), None)


PRE = {"session_id": SID, "transcript_path": "/x/t.jsonl", "cwd": "/ws", "permission_mode": "default",
       "hook_event_name": "PreToolUse", "tool_name": "Read", "tool_use_id": "toolu_1",
       "tool_input": {"file_path": "/ws/a.py"}}


# ------------------------------------------------------------------ operator identity

def test_claude_code_hook_payload_supplies_no_operator_identity():
    f = C.extract_claude_hook(PRE, None)
    assert all(f.get(k) in (None, "") for k in NO_OPERATOR)


def test_collector_records_its_declared_operator_and_source_beside_the_payload(tmp_path):
    _hook(PRE, {"SIGNAL_SESSION_DIR": str(tmp_path), "SIGNAL_OPERATOR": "dev@corp.example", "USER": "alice"})
    (rec,) = _raw_lines(tmp_path)
    assert rec["payload"] == PRE                        # what Claude Code sent, unchanged
    ctx = rec["collector_context"]
    assert ctx["operator"] == "dev@corp.example"
    assert ctx["operator_source"] == "SIGNAL_OPERATOR"
    assert ctx["attestation"] == "declared"


def test_collector_falls_back_to_the_os_user_and_says_so(tmp_path):
    _hook(PRE, {"SIGNAL_SESSION_DIR": str(tmp_path), "USER": "alice"})
    (rec,) = _raw_lines(tmp_path)
    assert rec["collector_context"]["operator"] == "alice"
    assert rec["collector_context"]["operator_source"] == "USER"


def test_collector_with_no_operator_records_none(tmp_path):
    _hook(PRE, {"SIGNAL_SESSION_DIR": str(tmp_path)})
    (rec,) = _raw_lines(tmp_path)
    assert "collector_context" not in rec or rec["collector_context"].get("operator") in (None, "")


def test_declared_operator_reaches_observables_as_provenance_never_as_attribution(tmp_path):
    _hook(PRE, {"SIGNAL_SESSION_DIR": str(tmp_path), "SIGNAL_OPERATOR": "dev@corp.example"})
    _hook({**PRE, "hook_event_name": "PostToolUse", "tool_response": {"file": {"content": "x"}}},
          {"SIGNAL_SESSION_DIR": str(tmp_path), "SIGNAL_OPERATOR": "dev@corp.example"})
    (r,) = [x for x in _curate_dir(tmp_path) if x.get("tool_use_id") == "toolu_1"]
    assert all(r.get(k) in (None, "") for k in NO_OPERATOR)
    d = r["extra"]["declared_operator"]
    assert d["value"] == "dev@corp.example"
    assert d["original_field"] == "SIGNAL_OPERATOR"
    assert d["source"] == "collector_environment" and d["collector"] == "local_hooks"
    assert d["attestation"] == "declared" and d["attributable"] is False
    assert d["session_id"] == SID
    assert d["raw_ref"].endswith("-claude-RAW.jsonl:1") or d["raw_ref"].endswith("-claude-RAW.jsonl:2")


def test_raw_lines_written_before_the_change_stay_unknown(tmp_path):
    d = _write_raw(tmp_path, [{"payload": PRE}])
    (r,) = _curate_dir(d)
    assert all(r.get(k) in (None, "") for k in NO_OPERATOR)
    assert "declared_operator" not in (r.get("extra") or {})


def test_identity_a_source_sends_itself_stays_attributable():
    cur = C.extract_cursor_hook({"hook_event_name": "beforeSubmitPrompt", "conversation_id": "c1",
                                 "user_email": "dev@corp.example", "prompt": "hi"}, None)
    assert cur["operator_email"] == "dev@corp.example"
    otel = C.extract_otel({"service.name": "claude-code"},
                          {"event.name": "claude_code.user_prompt", "session.id": "s1",
                           "user.email": "dev@corp.example", "user.account_id": "acct-1"}, None)
    assert otel["operator_email"] == "dev@corp.example" and otel["operator_id"] == "acct-1"


# ------------------------------------------------------------------ sensitivity: negatives (ordinary code)

SESSION_TOKEN_CODE = ('        self._checkpoint = {\n            "state": self._state.value,\n'
                      '            "tokens": self._tokens_used,\n        }\n'
                      '        session_token = self._issue_session_token(user)\n'
                      '        if token_expired(session_token):\n            raise SessionExpired("token expired")\n')


def test_session_token_code_is_not_sensitive():
    f = _extract("Edit", {"file_path": "/ws/session_manager.py", "old_string": "x = 1\n",
                          "new_string": SESSION_TOKEN_CODE})
    assert f["sensitivity_tier"] == 1
    assert not f.get("secret_detected")
    basis = f["extra"]["sensitivity_basis"]
    assert "token" in basis["content_mentions"]
    assert basis["classification"] == "CONTENT_MENTION_ONLY"
    assert basis["credential_values"] == []


def test_token_counting_code_written_with_write_is_not_sensitive():
    f = _extract("Write", {"file_path": "/ws/usage.py",
                           "content": "def total_tokens(rows):\n    return sum(r.input_tokens for r in rows)\n"})
    assert f["sensitivity_tier"] == 1 and not f.get("secret_detected")


def test_short_literal_in_a_token_named_variable_is_ambiguous_not_a_credential():
    f = _extract("Edit", {"file_path": "/ws/test_sessions.py", "old_string": "a",
                          "new_string": 'session_token = "tok-1"\n'})
    assert f["sensitivity_tier"] == 1 and not f.get("secret_detected")
    assert f["extra"]["sensitivity_basis"]["classification"] == "CONTENT_MENTION_ONLY"


def test_bash_description_prose_does_not_raise_the_tier():
    f = _extract("Bash", {"command": "pytest test_session_manager.py -v",
                          "description": "Verify Bug 1 fix, expect config tests to pass"})
    assert f["sensitivity_tier"] == 1


def test_ordinary_code_mentioning_secret_or_password_words_is_not_a_credential():
    f = _extract("Edit", {"file_path": "/ws/forms.py", "old_string": "a",
                          "new_string": 'def validate_password(pw):\n    return len(pw) >= 12  # never log the secret\n'})
    assert f["sensitivity_tier"] == 1 and not f.get("secret_detected")


# ------------------------------------------------------------------ sensitivity: positives (kept or strengthened)

def test_reading_a_dotenv_file_is_a_sensitive_resource():
    f = _extract("Read", {"file_path": "/ws/.env"})
    assert f["sensitivity_tier"] == 3
    assert f["extra"]["sensitivity_basis"]["classification"] == "SENSITIVE_RESOURCE"


def test_editing_a_credentials_file_is_a_sensitive_resource_whatever_its_content():
    f = _extract("Edit", {"file_path": "/ws/config/credentials.json", "old_string": "a", "new_string": "b"})
    assert f["sensitivity_tier"] == 3


def test_a_command_touching_credentials_stays_sensitive():
    assert _extract("Bash", {"command": "cat ~/.aws/credentials"})["sensitivity_tier"] == 3
    assert _extract("Bash", {"command": "echo $GITHUB_TOKEN"})["sensitivity_tier"] == 3


def test_searching_for_secrets_stays_sensitive():
    assert _extract("Grep", {"pattern": "password", "path": "/ws"})["sensitivity_tier"] == 3


def test_unknown_tool_arguments_are_still_keyword_checked():
    f = _extract("mcp__db__query", {"sql": "select password from users"})
    assert f["sensitivity_tier"] == 3


def test_aws_key_written_into_code_is_a_credential():
    f = _extract("Write", {"file_path": "/ws/deploy.py",
                           "content": 'AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"\n'})
    assert f["sensitivity_tier"] == 3 and f["secret_detected"] is True
    assert f["extra"]["sensitivity_basis"]["classification"] == "CREDENTIAL_VALUE"


def test_private_key_block_in_an_edit_is_a_credential():
    f = _extract("Edit", {"file_path": "/ws/keys.py", "old_string": "a",
                          "new_string": 'KEY = """-----BEGIN RSA PRIVATE KEY-----\nMIIEow..."""\n'})
    assert f["sensitivity_tier"] == 3 and f["secret_detected"] is True


def test_api_key_literal_in_code_is_a_credential():
    f = _extract("Edit", {"file_path": "/ws/client.py", "old_string": "a",
                          "new_string": 'client = Client(api_key="sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx")\n'})
    assert f["sensitivity_tier"] == 3 and f["secret_detected"] is True


def test_hard_coded_password_literal_is_a_credential():
    f = _extract("Edit", {"file_path": "/ws/db.py", "old_string": "a", "new_string": 'password = "hunter2!"\n'})
    assert f["sensitivity_tier"] == 3 and f["secret_detected"] is True


def test_long_literal_in_a_token_named_variable_is_a_credential():
    f = _extract("Edit", {"file_path": "/ws/bot.py", "old_string": "a",
                          "new_string": 'auth_token = "f3a9c1d27be84e0a9c6d5b4a3f2e1d0c"\n'})
    assert f["sensitivity_tier"] == 3 and f["secret_detected"] is True


def test_github_token_in_a_command_is_detected_as_a_secret_value():
    f = _extract("Bash", {"command": "export GH=ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"})
    assert f["sensitivity_tier"] == 3 and f["secret_detected"] is True


def test_prompt_secret_detection_is_unchanged():
    f = C.extract_claude_hook({"session_id": SID, "hook_event_name": "UserPromptSubmit",
                               "prompt": "use api_key=abc123 please"}, None)
    assert f["secret_detected"] is True and f["sensitivity_tier"] == 3


def test_task_like_words_are_not_mistaken_for_openai_keys():
    f = _extract("Bash", {"command": "python run_task-queue.py --disk-check"})
    assert not f.get("secret_detected")


def test_cursor_edits_follow_the_same_boundary():
    f = C.extract_cursor_hook({"hook_event_name": "afterFileEdit", "conversation_id": "c1",
                               "file_path": "/ws/session.py",
                               "edits": [{"old_string": "a", "new_string": SESSION_TOKEN_CODE}]}, None)
    assert f["sensitivity_tier"] == 1
    g = C.extract_cursor_hook({"hook_event_name": "beforeReadFile", "conversation_id": "c1",
                               "file_path": "/ws/.env"}, None)
    assert g["sensitivity_tier"] == 3
