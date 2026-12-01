---
name: cops-knowledge-policy-management
description: Maintain or extend the Knowledge & Policy Management COP package (collector/cops/packages/knowledge_policy_management) in signal-dashboard; use when changing its questions, metrics, policy store reading, version states, approval authority, conflicts, reported gaps, records, precedents, update candidates, the label order, the update-requirement drafting, policy_conflict memory, the independent verifier, harness or ground truth.
---

# Knowledge & Policy Management COP package

These are maintenance instructions for Claude Code. They are not the runtime's source of truth. The runtime reads
`collector/cops/packages/knowledge_policy_management/METRICS.yaml`, validated by `cop_package.validate`.

This is COP 17 in the build order. The workbook numbers it 16; the numberings are independent. Never infer build order
from the workbook or `docs/cops/cop_catalogue.json`.

## Where things are

- **Contract:** `METRICS.yaml`: KP-1 to KP-4 (COMPLETE_DELEGATION_DATA rows 240 to 246) and KP-5 (row 248 theme
  "Policy evolution"); the 17-metric mapping (14 observed never counted, 3 NOT_CALCULATED); `references`
  (`policy_registry/1` policy_store fields, reference_trust, decision_store, `agent_policy_mapping/1`,
  override_records);
  `pe_reported_gap_answers`; `gi_candidate_kind`; `not_read`; `upstream`; `update_answers`; `severity`,
  `confidence`, `responses`; `improvements`; `recipient`; `model_role: update_requirement_drafting` and `model`;
  `operations`.
- **Explanations:** `SPEC.md`, `INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md`, `DECISIONS.md`.
- **Ground truth:** `GROUND_TRUTH.yaml` (69 scenarios: 47 of the first build and 22 of revision 2; fixture corrections
  GT-F1 to GT-F4 at its head). The harness is `harness.py`.
- **Answers and label:** `collector/cops/runtime/cop_package.py`, Knowledge & Policy Management section:
  `kp_policy_ids`, `kp_mapping`, `kp_versions`, `_kp_validity`, `_kp_overrides`, `_kp_supersessions`, `kp_trust`, `kp_provenance`, `kp_authority`, `kp_conflicts`, `kp_dependencies`, `kp_covers`,
  `kp_reported_gaps`, `_kp1` to `_kp5`, `kp_precedents`, `observe_knowledge_policy_management`,
  `assess_knowledge_policy_management`, `kp_label`, `kp_current_scope`, `kp_preserved_findings`,
  `decide_knowledge_policy_management`, `_kp_drafting`, `interpreted_knowledge_policy_management`. The independent
  verifier is `collector/cops/runtime/kp_verifier.py`; it must never import or call the interpreter (D-KP19).
- **Rule:** `rules.knowledge_policy_management` computes the legacy reading (`_knowledge_policy_management_legacy`,
  kept in `cop_specific.legacy_reading`), then `_kp_questions` applies the package's decision.
- **Tool:** `tools.t_assess_knowledge_policy_questions`, last in `DETERMINISTIC_TOOLS["knowledge_policy_management"]`.
- **Verification profile:** `runtime/support.py` `_policy_knowledge` and `_policy_knowledge_independent_check`.
- **Model read-back:** `graph.INTERPRETED["knowledge_policy_management"]`; the package finding is always verified a
  second time and published; the drafting is `cop_specific.drafting`.
- **Edges (unchanged):** consumes Governance Intelligence and Policy Enforcement; consumed by Governance Architecture
  (which records the finding in `gap_levels.policy_knowledge`, label unchanged). No feedback edge.

## Rules that must hold

1. Another tenant's versions are counted, never read or reported. Free text (notes, descriptions, instructions, a
   status claiming approval, unknown fields) is never read.
2. Missing, unapproved, unauthorized, outdated, conflicting and ambiguous policy references stay distinguishable
   (answers and reason codes). Unverified approval authority never makes a policy CURRENT (P-AL1); never ship or
   invent an approver, a trust list or a policy.
3. This COP never decides whether an agent violated a policy: reported operations are checked for coverage only
   (`kp_covers`), Policy Enforcement's decisions are never re-decided.
4. A reported gap (Governance Intelligence, Policy Enforcement) keeps the reporter's evidence and is kept apart from an
   established defect (ESTABLISHED, NOT_PRESENT_NOW, NOT_ESTABLISHED). Unverified upstream findings are listed, not
   consumed.
5. Every update candidate is PROPOSED to the policy authority, approved false; nothing is published, amended, revoked,
   approved, granted or applied. Actions stay NONE or WATCH.
6. The model only drafts KP-5 wording for the package's candidates, accepted only with the package's label and
   action, only candidate_id and recommendation, and never wording that asserts an approval or a change in force.
7. Memory (own policy_conflict) is read through Context & Memory and is context only; an earlier recommendation never
   validates itself.
8. Legacy tools read every version regardless of tenant (I-KP3): never carry legacy claims or rationale text into the
   finding.
9. `signal_metrics` is unchanged; no threshold is added. Never edit GROUND_TRUTH.yaml expectations to match an output.
10. Applicability of an agent- or group-scoped version comes only from a verified `agent_policy_mapping/1`; the
    agent's identity alone never establishes it, and unresolved applicability stays INCONCLUSIVE (U-KP2).
11. Override records are checked as records only, never interpreted or granted (U-KP3). Validity periods are start
    inclusive, end exclusive (D-KP12). A draft never supersedes a version.

## Checks to run after a change

```
cd collector && python3 -m cops.packages.knowledge_policy_management.harness
python3 -m pytest ../tests/test_cop_package_knowledge_policy_management.py -q
```

Then every accepted COP harness, the full suite (`cd collector && python3 -m pytest -q ../tests`), the evaluation and
the bench, sequentially. After the evaluation and bench, restore `docs/cops/evaluation/RESULTS.md`, `results.json`
and `test_bench_results.json` with git checkout. Model replies in the harness and evaluation are scripted and
simulated; no real model is called.
