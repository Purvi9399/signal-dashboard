# Governance Architecture: interpretation

Observations, question-level interpretations, the final decision and independent verification are kept apart:

1. **Observations** (`tools.t_assess_architecture_questions`, `evidence_assessment.assess`): the case's rows and the
   estate's earlier sessions, the 21 metrics (observed, never counted), the repository's topology, the consumed
   findings as published, the legacy coverage matrix's latent observations, the required artifacts COPs lack in this
   case, and memory as context.
2. **Question interpretations** (`cop_package.observe_governance_architecture`): one answer per question with its
   basis and reason codes.
3. **Final decision** (`cop_package.decide_governance_architecture`, `rules._ga_questions`): label, confidence,
   severity, action, candidates, `detail`, limitations, `adequate_scope`.
4. **Independent verification** (`runtime/ga_verifier.py`, VS-01 component `architecture_independent_check`):
   recomputes the facts with its own code and opposes an unsupported label.

## Answers

- **GA-1.** Agents, tools and MCP servers of the case are listed. A verified Audit & Traceability finding: every
  answer in AT_CLEAN -> VISIBLE; any other -> PARTIALLY_VISIBLE (missing evidence, recorded with AT-4's untraced
  items). None, or unverified -> INCONCLUSIVE (MISSING_UPSTREAM, UNVERIFIED_UPSTREAM). Never drives the label: a
  partially visible case is missing evidence, not an architecture defect.
- **GA-2.** Gate: telemetry.collector_coverage or telemetry.unknown_share EXCEPTION, CRITICAL, UNKNOWN or absent ->
  INCONCLUSIVE (COVERAGE_OBSERVATION_INCOMPLETE). Otherwise an observed field with no owner, or an observed type not
  handled, is an active gap item -> GAP; none -> COVERED. Latent observations and unavailable mechanisms are recorded,
  never gaps.
- **GA-3.** CYCLE, UNKNOWN_PRODUCER, NO_CONTRACT or UNROUTED_CANDIDATE -> COORDINATION_GAP; a verified candidate that
  reached a recipient which ran, is verified, and does not account for it (by `METRICS.yaml accounting`) ->
  COORDINATION_INEFFECTIVE; otherwise COORDINATION_DEFINED. Edge differences, documented unwired feeds, producers or
  recipients that did not run, candidates routed to people and pairs without an accounting contract are observations.
- **GA-4.** Items, each with source, classification, lineage, counted and independent_sources:
  STRUCTURAL (a recurring blind spot naming a specified metric that was never built, DESIGNED_NOT_BUILT; an active gap
  item in two or more estate sessions, REPEATED_UNCOVERED_BEHAVIOUR), MECHANISM_UNAVAILABLE (an enterprise reference or
  mechanism not supplied), MISSING_EVIDENCE (Signal's own evidence not available), POLICY_CONTENT (a policy coverage
  answer; Knowledge & Policy Management's own attention label), OPERATIONAL_CONCERN (Governance Intelligence's
  recurring patterns and preserved concerns, lineage unchanged), UNCLASSIFIED (a requirement name nothing classifies;
  never guessed). Knowledge & Policy Management's status for a Governance Intelligence policy coverage candidate is
  attached to that item (ESTABLISHED, RESOLVED_NOW, NOT_ESTABLISHED, NOT_ASSESSED); its reading resting on the same
  candidate is correlated, never a second confirmation. Any STRUCTURAL -> STRUCTURAL_WEAKNESS; else no Governance
  Intelligence finding -> INCONCLUSIVE (MISSING_UPSTREAM); unverified or INCONCLUSIVE -> INCONCLUSIVE
  (UNVERIFIED_UPSTREAM); an UNCLASSIFIED item -> INCONCLUSIVE (UNCLASSIFIED_REQUIREMENT); else NO_STRUCTURAL_WEAKNESS.
- **GA-5.** Fields and types of the case session absent from every earlier session: an unowned one ->
  NOT_KEEPING_PACE; all owned -> KEEPING_PACE; none -> NO_NEW_KINDS. No earlier session -> INCONCLUSIVE
  (INSUFFICIENT_HISTORY).

## Label, in this order

1. GA-2 INCONCLUSIVE -> INCONCLUSIVE (0.0, NONE).
2. GA-4 STRUCTURAL_WEAKNESS -> STRUCTURAL_CHANGE_RECOMMENDED (0.8, MEDIUM, WATCH).
3. GA-2 GAP, GA-3 COORDINATION_GAP or COORDINATION_INEFFECTIVE (GA-5 NOT_KEEPING_PACE with GA-2) -> GAP (0.8, MEDIUM,
   WATCH).
4. GA-4 INCONCLUSIVE for an UNCLASSIFIED item -> INCONCLUSIVE.
5. Otherwise ADEQUATE (0.6, NONE, NONE), qualified by `adequate_scope` (what was not assessed, the observations).

Constants are the legacy rule's, uncalibrated (U-GA9).

## Candidates

One per active gap item (COVERAGE_RESPONSIBILITY_REVIEW), coordination problem (COORDINATION_REVIEW) and structural
item (STRUCTURAL_CHANGE_REVIEW), addressed to `architecture_review` (people), status PROPOSED, approved false,
applied false. None for an unavailable mechanism or missing evidence (reference provisioning is kept separate).
`cop_specific.detail` is set by the package (uncovered_responsibilities as kind:name, inconsistent_dependencies,
proposed_owner None); the model's wording, when verified, is kept apart in `recommendations_by_model`.
