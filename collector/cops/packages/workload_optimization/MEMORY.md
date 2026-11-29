# Workload Optimization: memory

Policy (`memory.POLICIES["workload_optimization"]`, unchanged): writes optimisation_outcome; reads
optimisation_outcome and usage_baseline; tenant scope.

## Read

`tools.t_assess_workload_questions` reads both types through `tools._memory_lookup`, which calls
`cop_package.retrieve_memory`, Context & Memory's retrieval contract, as this COP. Only established (validated)
records are passed to the package. Context & Memory only retrieves: it is never asked whether work was redundant or
whether a change saved anything.

The package lists each record under WL-5 `basis.precedents` with `counted: false`. A precedent never changes an
answer, never counts as an earlier saving or an earlier repeat, and never validates itself (D-WL14).

## Write

The shared step (`graph.validate_memory_update`) writes optimisation_outcome for a verified REDUNDANT reading
(EFFICIENT is the quiet interpretation; INCONCLUSIVE is not written). The payload (`cop_specific.memory_payload`)
holds the five answers, the label, the unchanged repeats, who decided (package or model) and the precedents read.
A record is written VERIFIED at most; only an independent reviewer validates it (the COP's own validation is
denied).

purvi, 2026-11-29 (U-WL6, D-WL24): the record type stays optimisation_outcome for compatibility, but every record
this COP writes says what it is: `record_kind` detected_redundancy (REDUNDANT) or reading, `outcome_measured` false,
`intervention`, `measured_outcome` and `achieved_saving` null. An anticipated saving is never recorded as achieved.
When read back, a precedent is a measured outcome only when it names an intervention and a non-empty
measured_outcome; every other record (a recommendation, a detection, an anticipated saving) is listed with
`outcome_measured` false, `achieved_saving` null and `anticipated_read_as_achieved` false. Neither kind is ever
counted.
