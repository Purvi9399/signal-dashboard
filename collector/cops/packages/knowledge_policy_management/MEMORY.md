# Knowledge & Policy Management: memory

`memory.POLICIES["knowledge_policy_management"]` (unchanged): writes `policy_conflict`, reads `policy_conflict`,
scope tenant.

## Read

`tools.t_assess_knowledge_policy_questions` reads validated `policy_conflict` records through Context & Memory's
retrieval contract (`tools._memory_lookup`, `cop_package.retrieve_memory`): this tenant only, established records
only. They are listed in KP-4 `basis.memory_precedents` with `counted: false` and a PRECEDENT_NOT_COUNTED limitation.
They never change an answer, a candidate or a candidate's status (D-KP15): an earlier recommendation of this COP never
validates a new one, and a record saying an update was approved does not show it was. Harness:
`adversarial_memory_self_validation` (the same answers and candidates with and without the record).

This COP is not a second memory retrieval COP: historical policy versions come from the policy store itself, earlier
enforcement decisions from the decision store, and only its own records from memory. Policy Enforcement's
`enforcement_record` memory is not read, and no separate path for it is introduced (U-KP4, decided 2026-11-30):
precedents are verified, tenant-scoped decision-store rows, and memory never establishes an authorization.

## Write

`memory_payload` (graph.validate_memory_update, written VERIFIED when the finding is verified and the label is an
attention label): answers, label, in_force, operative, finding codes, conflict pairs, reported gaps with their status,
candidates (status PROPOSED, approved false), preserved findings, precedents read, drafting status. Nothing is
written for CURRENT or INCONCLUSIVE. This COP cannot validate its own record (`memory_self_validation_denied`).
