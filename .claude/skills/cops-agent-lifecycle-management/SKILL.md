---
name: cops-agent-lifecycle-management
description: Maintain or extend the Agent Lifecycle Management COP package (collector/cops/packages/agent_lifecycle_management) in signal-dashboard; use when changing its questions, metrics, agent_registry reading, configuration dimensions, the label order, the Runtime Monitoring or Interaction Discovery input, agent_profile memory, the independent verifier, harness or ground truth.
---

# Agent Lifecycle Management COP package

These are maintenance instructions for Claude Code. They are not the runtime's source of truth. The runtime reads
`collector/cops/packages/agent_lifecycle_management/METRICS.yaml`, validated by `cop_package.validate`.

This is COP 15 in the build order. The workbook numbers it 17; the numberings are independent. Never infer build order
from the workbook or `docs/cops/cop_catalogue.json`.

## Where things are

- **Contract:** `METRICS.yaml` holds:
  - the four questions AL-1 to AL-4 (workbook COMPLETE_DELEGATION_DATA rows 254 to 262; metrics row 265);
  - the 37-metric mapping (2 used, 13 observed never counted, 9 reported NO_THRESHOLD, 13 NOT_CALCULATED) and
    `not_calculated` (lifecycle.version_change, lifecycle.model_change, lifecycle.new_machine, first_last_seen,
    hook_config_removed);
  - `references` (agent_registry/1, reference_trust/1, lifecycle_transition_policy/1), `upstream`, `dimensions`
    (mcp_servers, model, permission_mode for AL-2; tool_version, machine for AL-3), `labels`, `not_blocking`,
    `unreachable`, `severity`, `confidence`, `responses`, `model_role: none`, `deviation_states` and `operations`.
- **Explanations:** `SPEC.md`, `INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md` and `DECISIONS.md`.
- **Ground truth:** `GROUND_TRUTH.yaml` (78 scenarios: 40 at build, 38 in revision 2; `superseded:` holds
  unattributed_approval, U-AL2). The harness is `harness.py`.
- **Answers and label:** `collector/cops/runtime/cop_package.py`, Agent Lifecycle Management section: `al_trust`,
  `al_verify_reference`, `al_verify_change`, `al_lifecycle_policy`, `al_registry`,
  `al_configuration`, `_al_classify`, `_al_outcome`, `_al1`, `_al23`, `_al4`, `_al_connectivity`,
  `observe_agent_lifecycle_management`, `assess_agent_lifecycle_management`, `al_label`, `al_unchanged_scope`,
  `_al_limitations`, `decide_agent_lifecycle_management`. The independent verifier is
  `collector/cops/runtime/al_verifier.py`; it must never import or call the interpreter (D-AL17).
- **Rule:** `rules.agent_lifecycle_management` computes the legacy reading (`_agent_lifecycle_management_legacy`, kept
  in `cop_specific.legacy_reading`), then `_al_questions` applies the package's decision.
- **Tool:** `tools.t_assess_lifecycle_questions`, last in `DETERMINISTIC_TOOLS["agent_lifecycle_management"]`.
- **Verification profile:** `runtime/support.py` `_lifecycle` and `_lifecycle_independent_check`.
- **Edges (unchanged):** `specs.SPEC_CONSUMES` (Runtime Monitoring, Interaction Discovery); consumed by Policy
  Enforcement (not read) and Classification & Tagging (context). No feedback edge.

## Rules that must hold

1. The agent is the session's operator. Identity and approvals are the registry's; a session without an operator, a
   missing, invalid, unverified or conflicting registry leaves AL-1 to AL-3 INCONCLUSIVE, never NEW, DRIFTED or
   UNCHANGED. A registry is verified only against the reference_trust configuration (source, provider, approver,
   effective periods); a populated field is never enough (U-AL1).
1a. An approved change counts only when verified (listed change approver on its date, for the field, independent,
   not the agent, dated on or before the session). An unverified approval leaves the value undetermined
   (INCONCLUSIVE, UNVERIFIED_APPROVAL), never unapproved (U-AL2).
2. A change, a new value, a new machine, a new MCP server or a new route is never drift by itself. Only a value
   outside a list the entry declares, with no approved change for this agent, is (DRIFTED). An absent list is not
   declared (never an empty allowlist): a new value it would govern is INCONCLUSIVE.
3. Disputed rows (collectors_agree false) never count; when they would change an answer it is INCONCLUSIVE.
4. AL-4 is always INCONCLUSIVE until actual approved lifecycle policy data is accepted; a valid
   lifecycle_transition_policy/1 is recorded with POLICY_NOT_ACTIVATED, never interpreted (U-AL3). A recorded lifecycle_state is
   reported and withholds UNCHANGED. INACTIVE and RETIRED stay unreachable. UNCHANGED is always qualified
   (`unchanged_scope`).
5. Interaction Discovery's NEW_ROUTE is recorded in AL-3 and `upstream_used`, never counted: it rests on the same
   mcp_server rows AL-2 compares. Keep it in `upstream_used` even when the registry is missing (the ID harness checks
   it).
6. Memory (agent_profile, route_record) is read through Context & Memory's retrieval contract and is context only. A
   route recorded as established is not an approval. The COP never validates its own record.
7. Registry free text (notes, instructions) is never read. Actions stay NONE, WATCH or ALERT; the package never
   registers, quarantines, updates, revokes, restricts or retires an agent.
8. `signal_metrics` is unchanged; no threshold is added. Never edit GROUND_TRUTH.yaml to match an output.

## Checks to run after a change

```
cd collector && python3 -m cops.packages.agent_lifecycle_management.harness
python3 -m pytest ../tests/test_cop_package_agent_lifecycle_management.py -q
```

Fixtures that supply an agent_registry must supply an authorized one (`synthetic.agent_registry`) and its trust
configuration (`synthetic.reference_trust`). Then every accepted COP harness, the full suite (`cd collector && python3 -m pytest -q ../tests`), the evaluation and
the bench, sequentially. After the evaluation and bench, restore `docs/cops/evaluation/RESULTS.md`, `results.json`
and `test_bench_results.json` with git checkout. No model is called by this COP.
