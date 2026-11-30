---
name: cops-governance-intelligence
description: Maintain or extend the Governance Intelligence COP package (collector/cops/packages/governance_intelligence) in signal-dashboard; use when changing its questions, metrics, decision ledger, event and pattern rules, blind spots, improvement candidates, the label order, the recommendation drafting, governance_review memory, the independent verifier, harness or ground truth.
---

# Governance Intelligence COP package

These are maintenance instructions for Claude Code. They are not the runtime's source of truth. The runtime reads
`collector/cops/packages/governance_intelligence/METRICS.yaml`, validated by `cop_package.validate`.

This is COP 16 in the build order. The workbook numbers it 11; the numberings are independent. Never infer build order
from the workbook or `docs/cops/cop_catalogue.json`.

## Where things are

- **Contract:** `METRICS.yaml`: the five questions GI-1 to GI-5 (workbook COMPLETE_DELEGATION_DATA rows 163 to 171;
  metrics row 173); the 41-metric mapping (26 observed never counted, 15 NOT_CALCULATED); `references`
  (decision_store, analysis_window, trend_method, agent_team_mapping, resource_ownership); `vocabulary` (each
  producer's concern, quiet, undecided, evidence_quality, change and context labels); `not_read`; `policy_coverage`;
  `upstream`; `labels`; `recurrence`; `severity`, `confidence`, `responses`; `improvements`; `model_role:
  recommendation_drafting` and `model`; `operations`.
- **Explanations:** `SPEC.md`, `INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md`, `DECISIONS.md`.
- **Ground truth:** `GROUND_TRUTH.yaml` (48 scenarios). The harness is `harness.py`; synthetic decision rows come from
  `synthetic.stored_decision`.
- **Answers and label:** `collector/cops/runtime/cop_package.py`, Governance Intelligence section: `gi_ledger`,
  `gi_events`, `gi_patterns`, `gi_blind_spots`, `_gi1` to `_gi5`, `observe_governance_intelligence`,
  `assess_governance_intelligence`, `gi_label`, `gi_no_pattern_scope`, `_gi_limitations`,
  `decide_governance_intelligence`, `_gi_drafting`, `interpreted_governance_intelligence`. The independent verifier is
  `collector/cops/runtime/gi_verifier.py`; it must never import or call the interpreter (D-GI17).
- **Rule:** `rules.governance_intelligence` computes the legacy reading (`_governance_intelligence_legacy`, kept in
  `cop_specific.legacy_reading` and `legacy_claims`), then `_gi_questions` applies the package's decision.
- **Tool:** `tools.t_assess_governance_questions`, last in `DETERMINISTIC_TOOLS["governance_intelligence"]`. It
  selects this tenant's and unscoped rows only.
- **Verification profile:** `runtime/support.py` `_governance` and `_governance_independent_check`.
- **Model read-back:** `graph.INTERPRETED["governance_intelligence"]`; the package finding is always verified a second
  time and published; the drafting is `cop_specific.drafting`.
- **Edges (unchanged):** consumes Classification & Tagging (context only), Recovery & Resilience, Incident Response;
  consumed by Knowledge & Policy Management and Governance Architecture. No feedback edge.

## Rules that must hold

1. Evidence is verified decisions. Another tenant's rows are never read; unscoped, unordered, after-evaluation,
   current-session, own and downstream (KPM, GA) rows are excluded and counted by reason. Free text is never read.
2. A concern counts only when verified and SUBSTANTIVE. Unverified, rejected and disputed readings are listed, never
   counted. Repeated rows of one COP for one session are one reading.
3. Readings of one session that share a source item or cite each other are one event, rooted at the earliest
   producer; correlated readings are never independent confirmation. Replayed events, events without a source item
   and events resting only on disputed rows are not counted.
4. RECURRING needs two independent sessions (U-GI1); a recurrence that needs uncounted material is INCONCLUSIVE.
   CONCENTRATED needs another agent or team to compare with; it never establishes illegitimacy. GI-3 states no trend
   (U-GI3). No window is applied (U-GI2).
5. The model only drafts GI-5 wording for the package's candidates, accepted only with the package's label and
   action; it never decides a pattern, blind spot, label, action or recipient.
6. Memory (governance_review, incident_outcome, classification_example) is read through Context & Memory's
   retrieval contract and is context only; an earlier governance conclusion never validates a new one.
7. Actions stay NONE or WATCH; nothing is enforced, applied or overridden.
8. The verifier restates the package's rules in full, not a narrower version: source items include the driver
   questions' basis (as `rk_source_items`), and PE's `entitlements` gap counts only where PE-1 says it applies
   (D-GI21). Test any new rule against a real runtime finding (the bench history), not only synthetic rows.
9. Team concentration only from an `agent_team_mapping/1` verified against `reference_trust/1` (D-GI22); the rows'
   team_id is never a team. Agent identity: one identity on the session's undisputed rows, not contradicted by a
   verified ALM AL-1 (D-GI23). Never ship or invent a mapping; fixtures come from `synthetic.agent_team_mapping`.
10. Label precedence never hides a verified concern: recurring patterns (and a concentration) beneath BLIND_SPOT stay
    in the answers, a claim, `cop_specific.preserved_concerns` and their own GI-5 candidate (D-GI24).
11. A draft is rejected for any recommendation field but candidate_id and recommendation (D-GI25).
12. `signal_metrics` is unchanged; no threshold is added. Never edit GROUND_TRUTH.yaml to match an output.

## Checks to run after a change

```
cd collector && python3 -m cops.packages.governance_intelligence.harness
python3 -m pytest ../tests/test_cop_package_governance_intelligence.py -q
```

Then every accepted COP harness, the full suite (`cd collector && python3 -m pytest -q ../tests`), the evaluation and
the bench, sequentially. After the evaluation and bench, restore `docs/cops/evaluation/RESULTS.md`, `results.json`
and `test_bench_results.json` with git checkout. Model replies in the harness and evaluation are scripted and
simulated; no real model is called.
