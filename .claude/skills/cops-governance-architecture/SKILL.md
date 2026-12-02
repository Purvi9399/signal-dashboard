---
name: cops-governance-architecture
description: Maintain or extend the Governance Architecture COP package (collector/cops/packages/governance_architecture) in signal-dashboard; use when changing its questions, metrics, field ownership, coverage gate, coordination checks, item classification, the label order, candidates, the recommendation drafting, coverage_gap memory, the independent verifier, harness or ground truth.
---

# Governance Architecture COP package

These are maintenance instructions for Claude Code. They are not the runtime's source of truth. The runtime reads
`collector/cops/packages/governance_architecture/METRICS.yaml`, validated by `cop_package.validate`.

This is COP 18 in the build order, the last COP packaged. Never infer build order from the workbook.

## Where things are

- **Contract:** `METRICS.yaml`: GA-1 to GA-5 (COMPLETE_DELEGATION_DATA rows 271 to 279, themes of row 282); the
  21-metric mapping (all observed, never counted); `not_calculated` (the 4 specs.py missing_metrics);
  `always_read_fields`, `known_observable_types`; `classification`; `recurrence`; `documented_unwired_feeds`;
  `accounting`; `references`; `upstream`; severity, confidence, responses; `improvements`; `recipient`;
  `model_role: architecture_recommendation_drafting`.
- **Explanations:** `SPEC.md`, `INTERPRETATION.md`, `MEMORY.md`, `CONNECTIONS.md`, `DECISIONS.md` (D-GA1 to D-GA16).
- **Ground truth:** `GROUND_TRUTH.yaml` (37 scenarios). The harness is `harness.py` (reuses the Governance
  Intelligence and Knowledge & Policy Management harness fixtures).
- **Answers and label:** `collector/cops/runtime/cop_package.py`, Governance Architecture section: `ga_architecture`,
  `ga_field_owners`, `ga_coverage`, `_ga1` to `_ga5`, `ga_requirement_class`, `ga_items`, `ga_candidates`,
  `observe_governance_architecture`, `assess_governance_architecture`, `ga_label`, `ga_adequate_scope`, `ga_detail`,
  `decide_governance_architecture`, `_ga_drafting`, `interpreted_governance_architecture`.
- **Independent verifier:** `collector/cops/runtime/ga_verifier.py`; it must never import or call the interpreter.
- **Rule:** `rules.governance_architecture` = `_governance_architecture_legacy` (kept in `cop_specific.legacy_reading`)
  then `_ga_questions`.
- **Tool:** `tools.t_assess_architecture_questions`, last in `DETERMINISTIC_TOOLS["governance_architecture"]`.
- **Verification profile:** `runtime/support.py` `_architecture`, `_architecture_independent_check`.
- **Edges (unchanged):** consumes Governance Intelligence, Knowledge & Policy Management, Audit & Traceability; no COP
  consumes it; no feedback edge. Never add one (I-GA1, I-GA2 are documented, unwired).

## Rules that must hold

1. Never repeat a consumed COP's decision: upstream findings are read as published, lineage unchanged; a correlated
   reading (same candidate, same sessions) is never an independent confirmation.
2. Missing evidence, an unavailable mechanism or enterprise reference, policy content (KPM UPDATE_REQUIRED/CONFLICT),
   operational concerns and unclassified requirements are never structural. STRUCTURAL only for DESIGNED_NOT_BUILT or
   REPEATED_UNCOVERED_BEHAVIOUR (D-GA9). Unclassified -> INCONCLUSIVE, never guessed.
3. This package's own question fields never make a field owned.
4. Candidates go to `architecture_review`, PROPOSED, approved false, applied false. Actions NONE or WATCH. Nothing
   changes topology, responsibilities, policies, thresholds, permissions or configuration.
5. The model only drafts wording for the package's candidates; rejected on a different label or action, unknown
   candidate, extra fields or asserting wording (`GA_ASSERTION`).
6. Memory is context only; an earlier recommendation never verifies a new one.
7. `signal_metrics` unchanged; no threshold added; never edit GROUND_TRUTH.yaml expectations to match an output;
   never invent an architecture registry, inventory, owner or approval.

## Checks to run after a change

```
cd collector && python3 -m cops.packages.governance_architecture.harness
python3 -m pytest ../tests/test_cop_package_governance_architecture.py -q
```

Then every accepted COP harness, the full suite (`cd collector && python3 -m pytest -q ../tests`), the evaluation and
the bench, sequentially. After the evaluation and bench, restore `docs/cops/evaluation/RESULTS.md`, `results.json`
and `test_bench_results.json` with git checkout. Model replies are scripted and simulated; no real model is called.
