# Governance Architecture: specification

COP 18 in the build order (the last COP packaged, 2026-12-01). The workbook numbers it 18; the numberings are
independent. `METRICS.yaml` is the machine-readable contract; this file explains it.

## Identity (confirmed against the canonical sources, DECISIONS.md "Identity confirmed")

- **Behavioural question** (COMPLETE_DELEGATION_DATA row 271 column 2): "Does the overall governance system
  adequately cover the enterprise's agent ecosystem?". `specs.py`: "Does the current governance architecture
  adequately cover the estate and the behaviours actually occurring?" (unchanged).
- **Labels** (`specs.py`, unchanged): ADEQUATE, GAP, STRUCTURAL_CHANGE_RECOMMENDED, plus INCONCLUSIVE.
- **Actions** (`specs.py` permitted_actions, unchanged): NONE, WATCH.
- **Authority** (agents-harness row 22): "Analyze, recommend architecture changes, initiate controlled design/change
  workflow. No direct runtime enforcement." This COP never changes the topology, a COP's responsibilities, a policy,
  a threshold, a permission or production configuration, and never re-decides another COP's finding.
- **Memory** (agents-harness row 22 "Architecture versions, coverage maps, historical gaps, relationship topology";
  `memory.POLICIES`, unchanged): writes coverage_gap, reads coverage_gap and governance_review, tenant scope. MEMORY.md.
- **Consumes** (`specs.SPEC_CONSUMES`, unchanged): Governance Intelligence, Knowledge & Policy Management, Audit &
  Traceability. No COP consumes it. CONNECTIONS.md.

## The five questions (one per theme of row 282 column 5)

| Id | Row | Theme | Question | Outcomes |
|---|---|---|---|---|
| GA-1 | 271 | Visibility | Do we have an accurate picture of the enterprise's agents, tools, services and interaction topology? | VISIBLE, PARTIALLY_VISIBLE |
| GA-2 | 273 | Coverage | Are all relevant agent activities, resources and interaction boundaries covered by appropriate governance mechanisms? | COVERED, GAP |
| GA-3 | 275 | Coordination | Are the responsibilities and relationships between COPs sufficiently defined to avoid governance gaps or conflicting decisions? | COORDINATION_DEFINED, COORDINATION_GAP, COORDINATION_INEFFECTIVE |
| GA-4 | 277 | Structural weaknesses | Are recurring incidents, missing evidence or unresolved findings revealing structural weaknesses in the governance architecture? | STRUCTURAL_WEAKNESS, NO_STRUCTURAL_WEAKNESS |
| GA-5 | 279 | Adaptability | Does the current governance architecture remain adequate as the enterprise's agents, capabilities and interaction patterns evolve? | KEEPING_PACE, NOT_KEEPING_PACE, NO_NEW_KINDS |

Each may also be INCONCLUSIVE, with a reason code.

## Metrics, observables, references and upstream findings per question

| Id | Registry metrics (all observed, never counted) | Observables | Enterprise reference | Upstream |
|---|---|---|---|---|
| GA-1 | telemetry.turn_linkage, telemetry.lane_linkage, telemetry.source_agreement, interaction.subagent_lanes, interaction.mcp_servers, insights.unattributed | row 271's 27 fields (agents, tools, MCP servers of the case) | enterprise inventory: none consumed (NOT_ASSESSED, I-GA1) | Audit & Traceability's five answers, AT-4 untraced |
| GA-2 | telemetry.collector_coverage and telemetry.unknown_share (gate only), insights.outside, insights.blocked, insights.no_oversight, insights.sensitive_unasked, insights.secrets | every field with a value and every observable type of the case session; owners from signal_metrics, the base list, the accepted packages' question fields | requirements.REQUIREMENTS artifacts (listed as unavailable mechanisms) | none |
| GA-3 | none | none (decision records) | the repository's COP topology (specs.py), read only; no architecture registry exists | every verified candidate of this cycle and its recipient's finding |
| GA-4 | insights.failed, insights.repetition, insights.retry, insights.stalled, oversight.fast_approvals, oversight.declined_inferred | row 277's 29 fields; the estate sessions each active gap item occurs in | none | Governance Intelligence GI-4 blind spots, preserved concerns, GI-1 recurring patterns; Knowledge & Policy Management label, KP-2 reported gaps; memory as context |
| GA-5 | access.first_seen_mcp, path.transition_novelty | row 271's fields, compared with the estate's earlier sessions | none | none |

The four `specs.py` missing_metrics (observable_field_status_per_tool, cops_coverage, unhandled_exceptions,
repeated_escalations) are NOT_CALCULATED: no definition is approved (`METRICS.yaml not_calculated`).

## Deterministic and model responsibilities, question by question

| Id | Deterministic | Model |
|---|---|---|
| GA-1 | entity listing; reading Audit & Traceability's answers as given | none |
| GA-2 | ownership of each field and type (`ga_field_owners`, `ga_coverage`); the coverage gate | none |
| GA-3 | cycle, unknown producer, missing contract, unrouted and unaccounted candidates; observations (`_ga3`) | none |
| GA-4 | item classification (`ga_items`, `ga_requirement_class`), recurrence, lineage | none |
| GA-5 | new kinds against earlier sessions (`_ga5`) | none |
| label, action, candidates, detail | `ga_label`, `ga_candidates`, `ga_detail`, `decide_governance_architecture` | drafting only (below) |

The model (`profiles.LLM_COPS`, Sheet1 row 80 "LLM") is consulted only when the label is GAP or
STRUCTURAL_CHANGE_RECOMMENDED with candidates. Permitted output: `detail.recommendations` [{candidate_id,
recommendation}] for the package's candidate ids, at most 600 characters each, with the package's label and action.
It is rejected when the label or action differs, a candidate is unknown, a field other than candidate_id and
recommendation is set, or the wording asserts an architecture change, approval or reassignment was made or is in
force (`GA_ASSERTION`). Fallback: the package's finding is verified on its own and published; the drafting is
UNAVAILABLE or REJECTED. The model never invents a governance requirement, an architecture change, an owner or an
approval. Independent check: `runtime/ga_verifier.py` (D-GA16), sharing no interpreter code.
