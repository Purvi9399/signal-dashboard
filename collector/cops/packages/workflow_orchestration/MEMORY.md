# Workflow Orchestration: memory

Policy (`memory.POLICIES["workflow_orchestration"]`, unchanged): writes workflow_failure; reads workflow_failure and
context_integrity_finding; agent scope.

## Read

`tools.t_assess_workflow_questions` reads both types through `tools._memory_lookup`, which calls
`cop_package.retrieve_memory`, Context & Memory's retrieval contract, as this COP. Only established (validated)
records are passed to the package. Context & Memory only retrieves: it is never asked whether context was lost, a
workflow drifted or records contradict each other.

The package lists each record under WO-1 `basis.precedents` with `counted: false`. A precedent never changes an
answer, never counts as an earlier stall, retry or failure, and never validates itself (D-WO13). VS-01 treats the
COP's own records as not independent (U-CM9).

## Write

The shared step (`graph.validate_memory_update`) writes workflow_failure for a verified reading other than NORMAL.
The payload (`cop_specific.memory_payload`) holds the five answers, the label, the declared-dependency violations,
the stall events, the number of verified delegations, who decided (package or model) and the precedents read. A
record is written VERIFIED at most; only an independent reviewer validates it (the COP's own validation is denied).
NORMAL and INCONCLUSIVE are not written.
