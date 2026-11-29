# Agent Lifecycle Management: memory

Policy (`memory.POLICIES["agent_lifecycle_management"]`, unchanged): writes agent_profile; reads agent_profile and
route_record; agent scope.

## Read

`tools.t_assess_lifecycle_questions` reads both types through `tools._memory_lookup`, which calls
`cop_package.retrieve_memory`, Context & Memory's retrieval contract, as this COP. Only established (validated)
records are passed to the package. Context & Memory only retrieves: it is never asked whether an agent is registered
or a change approved.

The package lists agent_profile records under AL-4 `basis.precedents` and route_record records under AL-3
`basis.route_records`, each with `counted: false`. A precedent never changes an answer, never counts as an earlier
approval or an earlier drift, and never validates itself. A route Interaction Discovery recorded as established is not
an approval: only the registry approves (D-AL16).

## Write

The shared step (`graph.validate_memory_update`) writes agent_profile for a verified NEW, DRIFTED or CHANGED reading
(UNCHANGED is the quiet interpretation; INCONCLUSIVE is not written). The payload (`cop_specific.memory_payload`)
holds the four answers, the label, the configuration compared (values, new, unapproved, per dimension), the registry
status, whether it was verified against the trust configuration (revision 2, U-AL1), its provenance and the
precedents read. An unverified registry gives INCONCLUSIVE, which is not written. A record is written VERIFIED at most; only an independent reviewer
validates it (the COP's own validation is denied).
