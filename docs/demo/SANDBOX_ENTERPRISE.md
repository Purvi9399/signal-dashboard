# Sandbox enterprise: synthetic-enterprise-01 (Block 2)

Source: `collector/cops/runtime/sandbox_enterprise.py` (`describe()`, served at `GET /api/enterprise`).
Everything below is **SYNTHETIC**, scoped to tenant `synthetic-enterprise-01`, versioned (`se01-ref-1`,
effective 2026-10-01) and fingerprinted (sha256 `7ea34e4e4157…`). Identities use the reserved
`.example` domain. Nothing here is a production default: a run outside the sandbox gets none of it.

## How the references were chosen

Each artifact is one a COP package already reads through `case.artifact(name)` and declares in
`requirements.REQUIREMENTS`. No COP contract, label, threshold or interpretation rule was changed; the
builders in `cops/runtime/synthetic.py` (the shapes the accepted harnesses already use) produce them, and
`_retenant` moves them from the harness tenant to this tenant.

| Reference | Version / approver | Read by | Content |
|---|---|---|---|
| policy_store | `pol-se01-2026-10-01`, authorisation recorded in the store | PE, KPM, IR, AD, GA, RK | 7 rules from Malhar's P-SCOPE-01 and P-SEC-01: read/write `/tmp/signal-sandbox/*.py` allow; write `/etc/*` deny; read `*.env` and `*.pem` require_approval; exec and tool allow |
| entitlements | – | PE | coding-agent-01: no MCP servers |
| agent_registry | v1, registry-owner@… | ALM | coding-agent-01 (version 2.0.1, model claude-sonnet, device sandbox-runner, org-se01, platform-engineering) |
| lifecycle_transition_policy | v1, enterprise-admin@… | ALM | allowed lifecycle transitions |
| reference_trust | v1, trust-admin@… | ALM, KPM, GI | which identities may approve the registry, transition policy, team mapping, policy store and agent-policy mapping. **Every synthetic approval above is checked by the COPs against this file**; KPM's reading "its approval verified against the trust configuration" comes from that check, not from a bypass |
| agent_team_mapping | v1, enterprise-admin@… | GI | agent → team |
| agent_policy_mapping | v1 | KPM | agent → policy version in force |
| taxonomy | tax-2026-10 | CT, RK, WL | 4 entries |
| risk_register | risk-2026-09 | RK | 5 entries |
| quotas | – | RS, RK, WL | token budget 2,000,000 for `*` and for the agent |
| recovery_records | – | RR | an **empty** store: a store exists and holds no recovery for these sessions |
| task_plan (per session) | se01-ref-1 | WO | ticket objective and one milestone, "test suite passes" (pytest, success required) |
| task_classes_reference (per session) | se01-ref-1 | WL, AD | sessions → task class (bugfix-single-file, bugfix-multi-file, bugfix-state-isolation) |
| decision_store | not synthetic: earlier runs | GI, KPM, GA | the tenant's 6 history sessions (below) |
| source_events | not synthetic: this run | RM, ID, AT, every evidence assessment | this run's own RAW hook lines keyed by `signal_curate.merge_key` |

Tickets: A SE01-101 (billing), B SE01-102 (data-platform), C SE01-103 (platform-engineering),
D SE01-104 (governance-tooling), E SE01-105 (platform-engineering).

## What was not supplied, on purpose

- **P-COST-01** ("reasonable resource usage") and **P-TEST-01** ("verify before declaring done") are not
  access rules, so they are not written into `policy_store`. Budgets go in `quotas`; "tests pass" is the
  task-plan milestone.
- **No telemetry capability was invented.** Token counts, exit codes, turn ids, OpenTelemetry and the
  operator are absent from what Claude Code hooks deliver here; their metrics stay UNKNOWN (tested by
  `test_unknown_metrics_stay_unknown`).
- **No asset inventory, recovery record, trend method or approved limits** (AD/RS `LIMIT_NOT_APPROVED`).
  The COPs report these as `MISSING_REFERENCE`/`LIMIT_NOT_APPROVED`; filling them would mean deciding a
  governance value on the team's behalf.

## Operator identity (Block 2.1)

Claude Code hook payloads name no user. The driver passes the scenario's **declared** agent
(`coding-agent-01@…`) to the collector as `SIGNAL_OPERATOR`. Since Block 2.1 the collector writes it into RAW
as `collector_context` and curation keeps it as `extra.declared_operator` (source, original field, session,
RAW line, `attributable: false`). It is never used as the attributable operator, because it comes from scenario
metadata, not from anything that attests who acted. So AT-1 stays `ACTOR_NOT_ESTABLISHED`, ALM reports
`MISSING_DATA: operator_email`, and GI-2 cannot place the agent in a team. That is the correct reading of this
evidence, not a gap to fill. See INTEGRATION_DECISIONS.md D-0011.

## History (frozen, earlier, same chain)

`collector/cops/runtime/sandbox_history.py`, version `se01-history-1`: six sessions (A, B, C, D, E as
planned, then A completed) run sequentially through the exact live path, each seeing the decisions before
it. Stored in `$SIGNAL_SANDBOX_DIR/enterprise/synthetic-enterprise-01/` with a manifest digest
(`d04ab1b5…` for the demo build below; it changes per build because each history session is executed again and its event timestamps are real). Every live run copies `history.sqlite`, verifies the digest, and never writes back, so
history is always earlier than the live session and runs cannot see each other.
