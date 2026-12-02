# Governance Architecture: memory

`memory.POLICIES["governance_architecture"]` (unchanged): writes `coverage_gap`, reads `coverage_gap` and
`governance_review`, scope tenant.

## Read

`tools.t_assess_architecture_questions` reads validated `coverage_gap` (this COP's) and `governance_review`
(Governance Intelligence's) records through Context & Memory's retrieval contract (`tools._memory_lookup`,
`cop_package.retrieve_memory`): this tenant only, established records only. They are listed in GA-4
`basis.memory` with `counted: false` and a MEMORY_NOT_COUNTED limitation. They never change an answer, an item, a
candidate or a status (D-GA13): an earlier architecture recommendation never verifies a new one, and a record saying a
change was approved does not show it was. Harness: `memory_not_verification`.

## Write

`memory_payload` (graph.validate_memory_update, written VERIFIED when the finding is verified and the label is an
attention label): answers, label, active gap items, structural items, coordination problems, candidates (status
PROPOSED, approved false), memory read, drafting status. Nothing is written for ADEQUATE or INCONCLUSIVE. This COP
cannot validate its own record (`memory_self_validation_denied`).
