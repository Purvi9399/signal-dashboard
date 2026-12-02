# Governance Architecture: connections

## Upstream, current cycle (`specs.SPEC_CONSUMES`, unchanged edges)

| Producer | What is read | Counted as |
|---|---|---|
| Audit & Traceability | verified finding: its five answers, AT-4 `basis.not_traced` | GA-1 visibility, as given; never re-decided |
| Governance Intelligence | verified finding: GI-4 `basis.blind_spots` (recurring), `preserved_concerns`, GI-1 recurring patterns, `candidates` | GA-4 items with lineage (finding id, sessions, readings, decision and finding ids); its COVERAGE_REVIEW candidates to this COP are accounted for by item lineage; its POLICY_COVERAGE_REVIEW candidates to Knowledge & Policy Management are checked for accounting (GA-3) |
| Knowledge & Policy Management | verified finding: label, answers, update requirements, KP-2 `basis.gaps` | POLICY_CONTENT, never an architecture defect alone; the status of a Governance Intelligence policy coverage candidate; correlated with that candidate, never a second confirmation |

An unverified finding is listed, not consumed. Each verified one is recorded once in `upstream_used` with what it was
counted as. The legacy `gap_levels.audit` and `gap_levels.policy_knowledge` records are kept unchanged (D-KP20).

## Downstream

None (`consumers("governance_architecture") == ()`). Candidates go to people (`architecture_review`), never to a COP.

## Documented but not wired (observations, I-GA1, I-GA2)

agents-harness row 22 says this COP consumes Interaction Discovery and Lifecycle; many-to-many row 23 says it feeds
Runtime Monitoring, Audit & Traceability, Governance Intelligence and Knowledge & Policy Management. None is wired:
adding the feeds back would create cycles (each of those is upstream of this COP), and the consumption of ID and ALM
needs a contract. GA-3 records them as DOCUMENTED_UNWIRED_FEED.

## Topology

No edge added or removed; the graph stays acyclic (harness `topology`, `gi_kpm_ga_downstream`).
