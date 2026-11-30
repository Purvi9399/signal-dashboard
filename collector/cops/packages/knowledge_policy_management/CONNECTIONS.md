# Knowledge & Policy Management: connections

## Upstream, current cycle (`specs.SPEC_CONSUMES`, unchanged edges)

| Producer | What is read | Counted as |
|---|---|---|
| Governance Intelligence | verified finding: `candidates` of kind POLICY_COVERAGE_REVIEW addressed to this COP, GI-4 `basis.blind_spots` (answers, missing, sessions) | a reported coverage gap, checked against the policy records (ESTABLISHED, NOT_PRESENT_NOW, NOT_ESTABLISHED); the reporter's evidence kept unchanged |
| Policy Enforcement | verified finding: `cop_specific.policy_version`, PE-1 `basis.no_rule` | the version in use (KP-1) and reported unaddressed operations (KP-2), coverage only |

An unverified finding of either is not consumed; Governance Intelligence's is listed UNVERIFIED_UPSTREAM. Both are
recorded in `upstream_used` with what they were counted as, and cited by an upstream claim.

## Upstream, earlier cycles (the decision store)

This tenant's verified SUBSTANTIVE Policy Enforcement decisions (KP-4 precedents; the operations behind a Governance
Intelligence candidate). Own decisions and Governance Architecture's are never evidence (`not_read`, a cycle).

## Downstream (`specs.SPEC_CONSUMES`, unchanged edges)

Governance Architecture consumes this COP. Its legacy rule now records this COP's verified finding additively in
`gap_levels.policy_knowledge` (label, finding id, answers, update requirements, "PROPOSED ... none approved or
applied") and `upstream_used`; its label is unchanged by it (D-KP20, harness `gi_kpm_ga_chain`:
Governance Intelligence → this COP → Governance Architecture). How Governance Architecture uses it for its label is
its own package's decision.

The workbook's many-to-many row 21 says this COP "feeds Policy Enforcement, Risk Mitigation, Governance
Architecture". Policy Enforcement and Risk Mitigation are not wired: Policy Enforcement is upstream of this COP, so an
edge back would be a cycle; Risk Mitigation would need a new edge and a contract (I-KP1).

## Topology

Consumes (governance_intelligence, policy_enforcement); consumed by governance_architecture; no feedback edge; cycle
free (harness `topology`).

## Enterprise reference data

`reference_trust/1` gains an optional `policy_store` reference (sources, approvers), supplied by the enterprise
administrator (P-AL1). The synthetic fixture is `synthetic.reference_trust(policy_store=True)`; its identities are
fixtures. The policy registry contract itself is not approved (U-KP1).

## Memory

See MEMORY.md: own `policy_conflict` records through Context & Memory, context only.
