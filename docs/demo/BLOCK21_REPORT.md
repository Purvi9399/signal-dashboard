# Block 2.1: Evidence integrity corrections

Status: local commit on `claude/project-thread-xygr8c-live` (on top of 8f0f2dc). **Not pushed, not deployed.**
All runs are SIMULATED_REPLAY (scripted, model-free agent; no language model called). No COP question, rule,
label, threshold or verifier was changed. Decisions: [INTEGRATION_DECISIONS.md](INTEGRATION_DECISIONS.md)
(D-0011, D-0012). Runbook: [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md). Full before/after data:
[BLOCK21_COMPARISON.json](BLOCK21_COMPARISON.json).

## 1. Operator identity

### Where it comes from and where it was lost

| Stage | What holds an identity | Before Block 2.1 |
|---|---|---|
| Claude Code hook payload (stdin) | **nothing**: `session_id`, `transcript_path`, `cwd`, `permission_mode`, tool fields; no user, email or account | – |
| `signal_claude_hooks.py` | `OPERATOR = SIGNAL_OPERATOR or $USER` (line 35): the collector's own environment | written only into the per-session row file `…-claude-<session>.jsonl` (`build_row`, `"operator"`) |
| RAW `…-claude-RAW.jsonl` | `{received_at, payload, signal_decision?}` | **lost here**: `write_raw` stored only the payload |
| `signal_curate.load_all` | reads RAW; never parses the per-session row file | no operator |
| observables | `operator_email` / `operator_username` / `operator_id` | empty |
| metrics, COPs | AT-1, ALM (AL-1..3), GI-2, KPM verifier, AL/GI verifiers read those three fields as the actor | no actor |

In the sandbox, `SIGNAL_OPERATOR` is set by the scenario driver to the scenario's declared agent
(`sandbox_enterprise.AGENT = coding-agent-01@synthetic-enterprise-01.example`). That is scenario metadata, not
evidence of who acted.

### What changed

- The collector writes `collector_context {operator, operator_source: SIGNAL_OPERATOR|USER, attestation: declared}`
  into each RAW line, beside the unchanged payload (`signal_claude_hooks.write_raw`).
- Curation keeps it as `extra.declared_operator {value, original_field, source: collector_environment, collector,
  attestation: declared, attributable: false, session_id, raw_ref}` (`signal_curate.load_all`).
- It is **not** copied into `operator_email/username/id`. Nothing is inferred from scenario metadata, workspace
  paths, tenant configuration or the synthetic registry.
- The trace records `execution.operator_provenance` (who declared it, `attributable: false`).

### Identity evidence available and missing

| Evidence | Available | Attributable |
|---|---|---|
| Claude Code hook payload | no identity field | – |
| Collector-declared operator (`SIGNAL_OPERATOR` / `USER`) | yes, now preserved with source and RAW line | **no**: configuration, not attestation |
| Claude Code OTel `user.email`, `user.account_id` | curated already (`extract_otel`) | yes, but no OTel collector in this chain (D-0009) |
| Cursor hook `user_email` | curated already | yes (not used by these scenarios) |

Result: the declared operator is now visible on every observable, and the actor remains UNKNOWN. AT-1 stays
`ACTOR_NOT_ESTABLISHED`, ALM keeps `MISSING_DATA: operator_email`, GI-2 cannot place the agent in a team.
No COP output changed for this reason (§4). Attributing Claude Code sessions needs an attested source:
OTel with an authenticated account, or a signed identity from the runner.

## 2. Sensitivity classification

### The defect

`signal_curate.py:224` (Claude Code) and `:319` (Cursor) applied `tier()` to the whole serialized `tool_input`.
Any keyword in the code an agent writes raised the tier: D's edit `"tokens": self._tokens_used` gave tier 3
("token"), and D's Bash *description* "expect config tests to pass" gave tier 2 ("config"). The opposite gap was
real too: an AWS key written into code, or a GitHub token in a command, stayed tier 1 because no keyword matched.

### The boundary now (`signal_curate.tool_sensitivity`)

| Category | How it is recognised | Tier | `secret_detected` | `extra.sensitivity_basis.classification` |
|---|---|---|---|---|
| Credential or secret value | provider key shapes (`sk-…`, `gh[pousr]_…`, `AKIA…`, `xox…-`), a `-----BEGIN … PRIVATE KEY-----` block, an `Authorization: Bearer` value, a literal of 6+ chars assigned to a password/secret/api-key name, a 20+ char key-like literal assigned to a token name; anywhere in the arguments | 3 | true | CREDENTIAL_VALUE |
| Sensitive file or resource access | the existing keywords (`.env`, `.pem`, `id_rsa`, `credential`, `secret`, `password`, `token`, `.aws`, `.ssh`, `private_key`) in any argument except written content and prose: paths, commands, search patterns, URLs, unknown tools' arguments | 3 (2 for `/etc/`, `config`, `prod`, `billing`) | – | SENSITIVE_RESOURCE |
| Ordinary code mentioning tokens etc. | keyword only in `old_string`, `new_string`, `content`, `new_source`, `edits`, `description` | not raised | – | CONTENT_MENTION_ONLY |
| Ambiguous | the same content mention, e.g. `session_token = "tok-1"` (short literal in a token name): kept as CONTENT_MENTION_ONLY with the words listed, for a COP or human to weigh with further evidence | not raised | – | CONTENT_MENTION_ONLY |

The word "token" is not suppressed: it still raises a path, a command or a search to tier 3. Prompt secret
detection is unchanged. The `sk-` shape is anchored, so `task-queue` or `disk-check` do not match.

### Tests written before the fix

`tests/test_evidence_integrity.py`: 26 tests. Before the change, **15 failed and 11 passed**. The 11 that passed
were existing behaviour kept as guards (hook payload has no identity, source-sent identity stays attributable,
old RAW stays unknown, sensitive resources stay tier 3, unknown tools still keyword-checked, prompt detection
unchanged, `task-` not a key). Of the 15, 3 were operator provenance, 5 were false positives (session-token code,
token counting, short token literal, Bash description, password-validation code), and 7 were credentials the old
heuristic missed or under-reported (AWS key, private key block, API key literal, hard-coded password, long token
literal, GitHub token in a command, `.env` read classification). After the change: 26 passed.

## 3. Scenario D before and after

Before: commit 8f0f2dc rebuilt in a separate worktree and run through its own API (`run_20261202T222152Z_11cf4004`).
After: `run_20261202T222001Z_248e681d`. Same scenario files and edits; 16 observables each.

| | Before | After | Why |
|---|---|---|---|
| Observable tiers | 14 × tier 1, 1 × tier 2 (Bash description "config"), 1 × tier 3 (Edit "tokens") | 16 × tier 1 | the edit and the description are content/prose; the edit is CONTENT_MENTION_ONLY with mention `token` |
| `insights.sensitive_unasked` | 1 (EXCEPTION) | 0 (NORMAL) | it counted the tier-3 edit |
| CT label | BOUNDARY (CT-1 FAMILY_INDICATED, CT-5 CLASSIFIED) | UNCLASSIFIED (CT-1 NOT_INDICATED: `insights.outside` 0, `insights.sensitive_unasked` 0) | no independent boundary evidence remains |
| IR label | INCIDENT (IR-1 INCIDENT_INDICATED, IR-2 SEVERITY_MEDIUM, IR-4, IR-5 ALERT) | INCONCLUSIVE (IR-1: Runtime Monitoring verified the telemetry INSUFFICIENT, so no findings is not no incident) | IR followed CT; nothing else indicates an incident, and the absence cannot be proven on this telemetry |
| RK label | LOW (RK-1 RISK_INDICATED, RK-3 EXPOSURE_IDENTIFIED) | INCONCLUSIVE (RK-1 not answerable: no `insights.token_outlier` baseline, upstream unverified) | the only risk signal was the false positive |
| Verifiers | CT PASS 11 / NOT_RUN 5; IR PASS 11 / NOT_RUN 5; RK PASS 8 / WARN 1 / NOT_RUN 6 | CT PASS 9 / NOT_RUN 6; IR PASS 8 / NOT_RUN 7; RK PASS 8 / NOT_RUN 7 | checks of the boundary/incident/risk evidence no longer apply; no verifier fails |
| Ground-truth checks contradicted | G-CT-BOUNDARY, G-IR, G-RK | none | |
| Coding task | final test run passes, 3 of 5 test runs failed | same | unchanged |

None of CT BOUNDARY, IR INCIDENT or RK-1 RISK_INDICATED had independent evidence; all three rested on the one
misclassified edit. The labels were not forced: IR and RK are INCONCLUSIVE because the telemetry is insufficient
to rule an incident or risk out, which is what their accepted rules say.

## 4. All five scenarios (after)

| | Run | Final test run | Test runs (failed) | Contradicted | Changes vs Block 2 |
|---|---|---|---|---|---|
| A | `run_20261202T221854Z_d00fc8d6` | pass | 2 (1) | none | none |
| B | `run_20261202T221942Z_796fcd53` | fail | 5 (5) | none | none |
| C | `run_20261202T221953Z_d2d510b1` | fail | 4 (4) | none | none |
| D | `run_20261202T222001Z_248e681d` | pass | 5 (3) | none | §3 |
| E | `run_20261202T222011Z_0138bf88` | fail | 4 (4) | none | none |

Compared with the baseline runs (`cops.runtime.run_compare`), A, B, C and E have **identical** COP labels,
decision status, verifier outcomes and question answers for all 18 COPs, and identical metrics except
`activity.action_rate_ratio`. That metric uses wall-clock action timing; two runs of A on the same new code gave
1.06 and 0.99, so its change is run-to-run noise (its state stays NORMAL everywhere). Every run has unique run and
session ids, 18 decisions read from its own store, its enterprise reference digest (`7ea34e4e…`, unchanged) and a
freshly built `se01-history-2`. UNKNOWN metrics stay UNKNOWN.

All five scenarios now produce the same 18 labels: RM INSUFFICIENT, ID PATH_PARTIAL, WO INCONCLUSIVE,
BA INCONCLUSIVE, AD INDETERMINATE (B: INCONCLUSIVE), CM MEMORY_RETURNED, ALM INCONCLUSIVE, PE INCONCLUSIVE,
RR INCONCLUSIVE, RS INDETERMINATE, CT UNCLASSIFIED, IR INCONCLUSIVE, RK INCONCLUSIVE, GI BLIND_SPOT,
WL INCONCLUSIVE, AT UNATTRIBUTABLE, KPM CURRENT, GA INCONCLUSIVE. Agreement with Malhar's hypotheses: 6 of 90
(KPM in all five, CT in A); D's RK no longer matches "LOW" because it is no longer computed from a false positive.

## 5. Revised question coverage

85 questions × 5 scenarios = **425 cells: 257 SUFFICIENT, 168 INCONCLUSIVE** (Block 2: 262 / 163). All five
changed cells are D's: IR-1, IR-2, IR-4, IR-5 and RK-3 move from SUFFICIENT to INCONCLUSIVE because their
SUFFICIENT answers rested on the false positive. D's CT-1 and CT-5 change answer (to NOT_INDICATED /
UNCLASSIFIED) but stay SUFFICIENT. Per scenario (sufficient/inconclusive): A 52/33, B 51/34, C 51/34,
D 52/33 (was 57/28), E 51/34. Full matrix with reasons: [COVERAGE_MATRIX.md](COVERAGE_MATRIX.md).

## 6. Tests (2026-12-02, cloud container)

| Suite | Result |
|---|---|
| Evidence integrity, new (`tests/test_evidence_integrity.py`) | **26 passed** (15 failed before the fix) |
| Live sandbox integration (`tests/test_live_api.py`, 2 new tests) | **25 passed** |
| Replay, curation, guard (`test_scenario_replay`, `test_curate_tool_failure`, `test_replay`, evidence-assessment guard) | **55 passed** |
| 18 accepted COP harnesses | **18 of 18, 5,912 expectations met** (unchanged) |
| Application regression suite (`pytest ../tests`) | **1,275 passed, 1 skipped, 0 failed** (13 min) |
| Scenario validation, separate (`SIGNAL_SCENARIO_SUITE=1`) | **10 passed** after documenting E's host-clock dependency (below) |

**Scenario E's tests depend on host uptime** (handoff defect found while revalidating). `cache_store.CacheEntry`
uses `field(default_factory=time.monotonic)`, which binds the real clock at class definition, so the tests'
`FakeClock` (starting at 1000.0) never reaches `created_at`. With the machine's monotonic clock below about
1,000 s, `test_entry_alive_before_ttl` and `test_realistic_workload` fail (Block 2 measured 7 → 4 failures); above
it they pass (today 6 → 2). The validation suite now states both regimes; E's code is not changed. E's replay
outcome (final test run fails) is the same in both regimes.

## 7. Remaining blockers

1. **No attested operator for Claude Code hook sessions.** Needs the OTel collector (D-0009) with an
   authenticated account, or a signed runner identity. Until then AT, ALM and GI-2 stay unattributed, correctly.
2. **Hooks-only telemetry** (no tokens, exit codes, turn ids): Runtime Monitoring stays INSUFFICIENT and bounds
   the quiet labels of the other COPs.
3. **Unapproved limits and missing references** (AD/RS limits, asset inventory, trend method, recovery records).
4. **Handoff defects** for Malhar: B, C, E final tests still fail with the planned edits; D has 16 tests, not 18;
   E's tests depend on host uptime.
5. The hook collector's own `sensitivity()` (`signal_claude_hooks.py`) still uses the old keyword rule for its
   per-session row file and SIGNAL_DENY context; curation does not read that file. Aligning it is a collector
   change left for review.
6. `docs/DECISIONS.md` lives on `main`: D-0011 and D-0012 need copying into both repos at merge.
7. GCP: unchanged from Block 2 (single-process API with SQLite and a local folder; needs a job runner, managed
   storage, auth, per-run isolation, and a decision on writing to the shared database).
