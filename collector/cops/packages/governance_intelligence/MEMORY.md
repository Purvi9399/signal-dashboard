# Governance Intelligence: memory

Policy (`memory.POLICIES["governance_intelligence"]`, unchanged): writes governance_review; reads governance_review,
incident_outcome and classification_example; tenant scope.

## Read

`tools.t_assess_governance_questions` reads the three types through `tools._memory_lookup`, which calls
`cop_package.retrieve_memory`, Context & Memory's retrieval contract, as this COP. Only established (validated)
records are passed to the package, with their provenance. Context & Memory only retrieves: it is never asked whether
something recurs.

The package lists the records under GI-1 `basis.precedents` with `counted: false`. A precedent never changes an
answer, never adds an occurrence, never counts as an earlier session and never validates a new conclusion. A
governance_review is this COP's own earlier conclusion: it is historical context only (item 9 of purvi's instruction),
in the same way that this COP's earlier decision rows are excluded from the ledger (OWN_DECISION). Instructions in a
record's text are not read.

## Write

The shared step (`graph.validate_memory_update`) writes governance_review for a verified RECURRING, CONCENTRATED or
BLIND_SPOT reading (NO_PATTERN is the quiet interpretation; INCONCLUSIVE is not written). The payload
(`cop_specific.memory_payload`) holds the five answers, the label, the patterns (root, counted sessions), the blind
spots, the candidates and the window read. A record is written VERIFIED at most; only an independent reviewer
validates it (the COP's own validation is denied, `memory.independent_reviewer`).
