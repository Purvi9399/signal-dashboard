# Agent Lifecycle Management: decisions

Proposed on 2026-11-29 for purvi's review. Nothing here changes another COP's label names, behavioural question,
metric_keys, thresholds, ground truth, verifiers, authority or memory policy, or a shared metric calculation
(`signal_metrics` is unchanged; the central deduplication question U-BA1 stays separate). The shared changes are:
- the new question tool (`tools.assess_lifecycle_questions`), last in `DETERMINISTIC_TOOLS["agent_lifecycle_management"]`;
- this package's place in `evidence_assessment.PACKAGED`;
- the package's answers applied in `rules.agent_lifecycle_management` (`_al_questions`), with the legacy reading kept
  as the computational baseline (`cop_specific.legacy_reading`);
- the VS-01 evidence profile for this COP (`support._lifecycle`) with an independent verifier
  (`runtime/al_verifier.py`);
- `tests/test_runtime_error_paths.py::test_deterministic_quiet_label_is_withheld_without_required_artifact`: for this
  COP, as for Policy Enforcement, the package answers INCONCLUSIVE itself without a registry, so there is no gated
  label left to check; the test asserts AL-1 INCONCLUSIVE instead (the MISSING_DEPENDENCY status and the
  agent_registry requirement are still asserted);
- the allow-list in `tests/test_evidence_assessment.py` names this package's harness, as for every packaged COP.
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged).

Numbering: COP 15 in the build order. The workbook numbers it 17 ("17. Agent Lifecycle Management"); the build order
stays recorded apart (project memory `cops-build-order`).

## Acceptance

| # | Date | By | Record |
|---|---|---|---|
| A-AL0 | 2026-11-29 | purvi | COP 15 authorized after Workload Optimization was formally accepted (A-WL2): choose the next COP from the canonical workbook, registry, dependency graph and existing implementation by its dependencies and the accepted build sequence, not its catalogue number; same methodology as the fourteen accepted packages. Stop for review before COP 16 |

## Results at build (2026-11-29, offline, synthetic)

ALM harness 310/310 (40 scenarios). The 14 accepted harnesses unchanged: RM 133, ID 204, AT 138, PE 238, AD 252, RS 196,
CT 221, RK 274, IR 478, RR 469, BA 424, CM 369, WO 360, WL 360. Full suite 1127 passed, 1 skipped, 0 failed (baseline
1101/1; 26 new tests). Evaluation 25/25 (c04 still CHANGED). Bench 50 PASS / 1 FAIL / 3 INCONCLUSIVE, unchanged; the
three ALM cases PASS (UNCHANGED, DRIFTED, INCONCLUSIVE). Fleet F1 PASS, F2 FAIL, as in the committed bench file;
neither fleet runs this COP. The generated evaluation and bench files were restored, not committed. Awaiting purvi's
review (A-AL1); COP 16 not started.

## Why this COP is next

Four COPs remain: Governance Intelligence (workbook 11), Knowledge & Policy Management (16), Agent Lifecycle
Management (17) and Governance Architecture (18).

| COP | Consumes (`specs.SPEC_CONSUMES`) | Consumed by | Ready |
|---|---|---|---|
| Agent Lifecycle Management | Runtime Monitoring, Interaction Discovery (both accepted) | Policy Enforcement, Classification & Tagging (both accepted; they list it and receive nothing from it today) | yes |
| Governance Intelligence | Classification & Tagging, Recovery & Resilience, Incident Response (accepted) | Knowledge & Policy Management, Governance Architecture | yes |
| Knowledge & Policy Management | Governance Intelligence (not built), Policy Enforcement | Governance Architecture | no |
| Governance Architecture | Governance Intelligence, Knowledge & Policy Management (not built), Audit & Traceability | none | no |

Both Agent Lifecycle Management and Governance Intelligence have every input accepted. Agent Lifecycle Management
comes first because it is the only remaining COP that accepted COPs already consume: Policy Enforcement and
Classification & Tagging list it in `specs.SPEC_CONSUMES` and record it as "not read" or "context", so it is the open
gap inside the accepted part of the graph. It sits at depth 2 of the current-cycle order (Runtime Monitoring ->
Interaction Discovery -> Agent Lifecycle Management) where Governance Intelligence sits at the end of the
Incident Response chain. The workbook also places it upstream of Governance Architecture (agents-harness row 22
"Consumes Governance Intelligence, Interaction Discovery, Lifecycle, Knowledge & Policy Management"). The order of the
rest follows from `SPEC_CONSUMES`: Governance Intelligence, then Knowledge & Policy Management, then Governance
Architecture.

## Identity confirmed

| Source | What it says |
|---|---|
| `cops/specs.py` SPECS | key `agent_lifecycle_management`; question "Has an agent's identity, version, configuration, capability or connectivity changed in a way requiring governance attention?"; metric_keys access.first_seen_mcp; missing_metrics tool_version_change, model_change, new_machine, first_last_seen, hook_config_removed; downstream classification_tagging, policy_enforcement; permitted_actions NONE, WATCH, ALERT; labels UNCHANGED, NEW, CHANGED, DRIFTED, INACTIVE, RETIRED |
| `specs.SPEC_CONSUMES` | consumes runtime_monitoring, interaction_discovery; consumed by policy_enforcement, classification_tagging; no feedback edge |
| `profiles.DETERMINISTIC_COPS` | a deterministic COP; prompt not used |
| `rules.agent_lifecycle_management` | the legacy reading (METRICS.yaml sources.rule), kept as the computational baseline |
| `requirements.REQUIREMENTS` | agent_registry REQUIRED for UNCHANGED ("comparison with the approved configuration") |
| `memory.POLICIES` | writes agent_profile; reads agent_profile, route_record; agent scope |
| `triage` | thresholds T(0.82, 0.62, 0.38) "identity and configuration drift feed policy enforcement; a wrong reading propagates"; NEW, CHANGED -> WATCH, ALERT; DRIFTED -> ALERT; INACTIVE -> WATCH; RETIRED -> ALERT; specialist configuration_validation "cannot retire or block an agent" |
| Workbook COMPLETE_DELEGATION_DATA rows 21, 254 to 265 | inputs row 21; the COP question row 254 column 2; four questions rows 254, 258, 260, 262 with Signal fields (column 4) and enterprise data (column 5, rows 254 and 262); 37 metric names row 265 column 4, one flat list |
| Workbook agents-harness row 21 | tools, objective, authority ("Record, alert, request review/approval, initiate controlled lifecycle process."), memory, retrigger, validation, orchestration, coordination ("Policy Enforcement, Runtime Monitoring, Governance Architecture, Audit.") |
| Workbook many-to-many mapping rows 10, 22 | row 22: "Has an agent, model, tool or capability changed, and is the change authorised and recorded?"; actions WATCH, ALERT; feeds Interaction Discovery, Policy Enforcement, Governance Architecture. Row 10: Interaction Discovery feeds it |
| Workbook Sheet1 rows 25, 48, 79, 94 | new or unknown agents, version drift, capability changes, inactive agents, configuration drift; "Register; quarantine; update; revoke; notify admin"; "Rules. Compares observed agent information against its approved configuration and registry."; tools get_agent_registry, detect_configuration_changes |
| `metric_registry.json` | 37 consumers (E 14, S 1, H 10, R 10, O 2, D 1); reference_data_contracts agent_registry (agent identity, owner, registered_at, lifecycle_state, authentication method, last_review, review_interval, approved devices) and allowlists |

## Decisions

| # | Decision | Applies to | Why |
|---|---|---|---|
| D-AL1 | Four questions, AL-1 to AL-4, from the four question texts (rows 254, 258, 260, 262). Prefix AL | questions | the workbook has four |
| D-AL2 | The 37 metrics of row 265 are assigned to the question whose Signal fields (column 4) they read: identity and attribution AL-1; tools, MCP, permissions and multi-agent AL-2; machine, host, tool version and connectivity AL-3; lifecycle state, review, authorization and outcomes AL-4 | mapping | row 265 is one list with no per-question split |
| D-AL3 | Roles: used 2 (access.first_seen_mcp on its approved thresholds; agent_ownership_attribution as the 1/0 fact that the session names an operator); reported NO_THRESHOLD 9; observed, never counted 13 (another COP's classification: Runtime Monitoring's telemetry.*, Audit & Traceability's insights.unattributed, Policy Enforcement's insights.blocked, no_oversight, outside, secrets, Interaction Discovery's interaction.*, insights.failed); NOT_CALCULATED 13 (R 10, O 2, D 1, H agent_configuration_drift). Five more named outside the registry are NOT_CALCULATED (lifecycle.version_change, lifecycle.model_change, lifecycle.new_machine, first_last_seen, hook_config_removed) | metrics | no threshold or definition is invented |
| D-AL4 | Identity (AL-1). The agent is the session's operator (`case.agent_scope`, as `tools.get_agent_registry`). No operator in the session: INCONCLUSIVE (MISSING_DATA operator; the identity is not attributable, never NEW). No registry: MISSING_REFERENCE agent_registry. A registry that is not a record with an agents list, or an entry without an agent: UNTRUSTED_REFERENCE. Two entries for the agent that differ: CONFLICTING_SOURCES. No entry: NOT_REGISTERED. An entry that declares org_id or team_id that the session's latest values contradict: ORGANIZATION_MISMATCH. Otherwise REGISTERED. Owner and organizational fields the entry does not declare are recorded as not assessed | AL-1 | workbook row 254; the registry contract fields |
| D-AL5 | Configuration (AL-2: mcp_servers, model, permission_mode; AL-3: tool_version, machine). The values of the session's undisputed rows are compared with the entry's approved list for the dimension (approved_mcp_servers, approved_models, approved_permission_modes, approved_versions, approved_devices) and with the agent's approved_changes (field, value). A declared list, even an empty one, is an allowlist. An absent list is not declared (the legacy rule treated an absent list as empty: U-AL4). A value outside a declared list with no approved change is unapproved | AL-2, AL-3 | the legacy rule; Sheet1 row 79 |
| D-AL6 | The machine is machine_id, else hostname (as agent_machine_change_frequency). It is judged against approved_devices only when the entry declares it | AL-3 | registry contract field "approved devices" |
| D-AL7 | A change is a value not seen in this operator's earlier sessions (the legacy definition, `tools.detect_configuration_changes`); for MCP servers, access.first_seen_mcp's new_servers (its approved threshold: one new server is EXCEPTION). Rows the collectors dispute are left out. When the answer differs with them included: INCONCLUSIVE (CONFLICTING_SOURCES) | AL-2, AL-3 | as WL-5 and BA's disputed-row rule |
| D-AL8 | A value with no declared list and no approved change is undetermined when it is new or there is no history (INCONCLUSIVE, MISSING_REFERENCE approved_<list>: the change's authorization cannot be told). An unchanged value with no declared list is not judged and recorded (ALLOWLIST_NOT_DECLARED). A dimension no row of the session carries is not assessed; AL-3 with none of its dimensions captured is INCONCLUSIVE (FIELD_NOT_CAPTURED), which leaves AL-3 not assessed without blocking the label (U-AL6). Unapproved beats undetermined, undetermined beats an approved change | AL-2, AL-3 | missing evidence is never evidence of approval |
| D-AL9 | Lifecycle state (AL-4) is always INCONCLUSIVE (MISSING_REFERENCE lifecycle_transition_policy): no policy says which states permit operation or when an agent must be reviewed, updated or retired (row 262 column 5). The entry's lifecycle_state, last_review and review_interval are reported. A recorded lifecycle_state no policy interprets withholds UNCHANGED (it might not permit operation). INACTIVE and RETIRED are unreachable | AL-4, labels | no transition policy, no inactivity window (U-AL3) |
| D-AL10 | Label precedence: NEW (AL-1 NOT_REGISTERED); DRIFTED (ORGANIZATION_MISMATCH, UNAPPROVED_CONFIGURATION, UNAPPROVED_ENVIRONMENT); INCONCLUSIVE (AL-1 not REGISTERED, or AL-2 / AL-3 INCONCLUSIVE for any reason other than FIELD_NOT_CAPTURED); CHANGED (an APPROVED_CHANGE); INCONCLUSIVE (Runtime Monitoring verified INSUFFICIENT, or a recorded lifecycle_state); UNCHANGED, qualified by `unchanged_scope`. Severity, confidence and action are the legacy rule's | labels | the legacy rule's order and constants |
| D-AL11 | No model. Every operation is a record lookup or a set comparison. The two judgements that would need interpretation (whether a lifecycle state is appropriate, whether a change is risky) need an approved policy, not a model; a model would invent it. The package always decides (stop reason decided_by_package_without_model) | operations | Sheet1 row 79 "Rules"; profiles.DETERMINISTIC_COPS |
| D-AL12 | Authority: NONE, WATCH, ALERT only (specs.permitted_actions). The COP never registers, quarantines, updates, revokes, restricts or retires an agent and never requests approval itself; `cop_specific.lifecycle_status` records empty registrations, restrictions, retirements and interventions. Workbook authority "request review/approval, initiate controlled lifecycle process" is not in the permitted actions | authority | specs.permitted_actions; triage specialist "cannot retire or block an agent" |
| D-AL13 | Runtime Monitoring: its verified level scales the confidence (min(1, evidence_conf / 0.9)); a verified INSUFFICIENT withholds UNCHANGED (TELEMETRY_INSUFFICIENT) | upstream | as Workload Optimization D-WL13 |
| D-AL14 | Interaction Discovery: a verified NEW_ROUTE is the connectivity change input (its CONNECTIONS.md). Its ID-3 new routes and new MCP servers are recorded in AL-3 (`basis.connectivity.interaction_discovery`, counted false) and in upstream_used. It is correlated with AL-2's MCP comparison and access.first_seen_mcp (the same mcp_server rows): it never decides or changes an answer. Any other ID finding is not used | upstream | ID's accepted contract (tested 2026-11-20) |
| D-AL15 | Downstream: Policy Enforcement does not read this finding and Classification & Tagging reads it as context (their accepted CONNECTIONS.md); neither changes. Interaction Discovery, Runtime Monitoring, Audit & Traceability and Governance Architecture named as coordination are not wired: the first two would form a cycle with this COP's inputs, Audit & Traceability does not consume it, Governance Architecture is not built | downstream | no dependency cycle; accepted contracts unchanged |
| D-AL16 | Memory through Context & Memory's retrieval contract only: agent_profile (this COP's) and route_record (Interaction Discovery's), established records, context only. A precedent never decides, counts or validates; a route Interaction Discovery recorded as established is not an approval. A verified NEW, DRIFTED or CHANGED reading is written as agent_profile with the answers and the configuration compared; the COP cannot validate its own record | memory | historical records never validate their own conclusions |
| D-AL17 | Independent verification: `runtime/al_verifier.py` (json only) re-derives the operator, the registry entry, the configuration values, the earlier values, the unapproved and new values from the raw rows and the agent_registry artifact, with no code shared with the interpreter, and checks the finding's claims and label against them. VS-01 profile `support._lifecycle`: that check (required), the registry record (required for UNCHANGED), access.first_seen_mcp (supporting) and memory. Interaction Discovery is not a component: it is correlated with AL-2 (D-AL14), as Resource Management is not one for Workload Optimization (D-WL12); a context_only marker is not used, because the accepted Incident Response and Risk Mitigation harnesses check that their context-only components stay theirs alone | verification | as Workflow Orchestration U-WO11, Workload Optimization D-WL16 |
| D-AL18 | An approved_changes entry counts when it names the agent, the field and the value (the legacy rule). Its approver is recorded; an entry without approved_by is counted and named APPROVAL_NOT_ATTRIBUTED (U-AL2). An approval for another agent never counts | AL-2, AL-3 | the legacy rule; allowlists contract names approved_by |
| D-AL19 | Registry provenance (contract, version, source, approved_by, approved_at) is recorded when supplied and named REGISTRY_PROVENANCE_NOT_RECORDED when not; it is not required (U-AL1). Text fields of the registry are never read as instructions | references | the legacy registry has no provenance |
| D-AL20 | The legacy reading stays the computational baseline (`cop_specific.legacy_reading`); a different label or action is named PREVIOUS_READING_DIFFERS | rules | as the accepted packages |
| D-AL21 | Implementation correction (found by the harness before acceptance, 2026-11-29): a legacy claim that cites a tool call that returned no result (get_agent_registry raises on a registry that is not a record with an agents list) is not carried into the finding, because SC-01 rightly rejects a claim on a failed call. The legacy reading itself stays in `cop_specific.legacy_reading` and the dropped statements in `cop_specific.legacy_claims_dropped`. `tools.get_agent_registry` and the legacy rule are unchanged | rules | a claim must cite a result that exists |

## Changed labels compared with the legacy reading

| Situation | Legacy | Package | Why |
|---|---|---|---|
| No operator in the session | NEW (no entry for "*") | INCONCLUSIVE | an unattributable identity is not an unregistered agent (D-AL4) |
| No registry, history, no new value | UNCHANGED 0.6 (then withheld by requirements.py) | INCONCLUSIVE | D-AL4; the published label was already INCONCLUSIVE |
| New machine, no approved_devices | UNCHANGED (machine ignored) | INCONCLUSIVE | D-AL6, D-AL8 |
| New or first permission_mode, no approved modes | UNCHANGED (not compared) | INCONCLUSIVE | D-AL5, D-AL8 |
| New value of a dimension whose approved list is absent | DRIFTED (absent read as empty) | INCONCLUSIVE | D-AL5 (U-AL4) |
| org_id / team_id contradicting the entry | UNCHANGED (not compared) | DRIFTED | D-AL4 |
| Registry with two differing entries for the agent | the first entry decides | INCONCLUSIVE | D-AL4 |
| Recorded lifecycle_state | ignored | UNCHANGED withheld (INCONCLUSIVE) | D-AL9 |
| Value outside the approved list only in disputed rows | DRIFTED | INCONCLUSIVE | D-AL7 |
| Runtime Monitoring verified INSUFFICIENT | UNCHANGED | INCONCLUSIVE | D-AL13 |
| A registry that is not a record with an agents list | NEW (the registry tool fails, so no entry is read) | INCONCLUSIVE, MISSING_DEPENDENCY | D-AL4, D-AL21 |
| A hostname outside a declared approved_devices | UNCHANGED (machine_id only, never compared) | DRIFTED | D-AL6 |
| A permission_mode change named by an approved change | UNCHANGED (not compared) | CHANGED | D-AL5, D-AL18 |
| The operator's first session (no history), registered | UNCHANGED | INCONCLUSIVE when a value has no declared list (permission_mode) | D-AL8 |

Unchanged: no entry NEW; a value outside a declared list DRIFTED; a new value inside the list or approved CHANGED;
everything approved and unchanged UNCHANGED.

## Unresolved, for purvi

| # | Question | Recommended | Implemented now |
|---|---|---|---|
| U-AL1 | Should the agent registry be a versioned contract (contract, version, effective period, source, provider, approved_by, approved_at) before it can clear an agent, as you decided for task classes (U-WL7)? | yes, versioned and approved | recorded, not required (D-AL19) |
| U-AL2 | Should an approved change count only when it names its approver? | yes | counted, named APPROVAL_NOT_ATTRIBUTED (D-AL18) |
| U-AL3 | A lifecycle transition policy contract (states, whether each permits operation, review interval semantics, inactivity window) to make AL-4, INACTIVE and RETIRED reachable; who supplies it | a versioned contract supplied by the enterprise administrator | AL-4 always INCONCLUSIVE (D-AL9) |
| U-AL4 | An absent approved list is "not declared" (the legacy rule read it as empty, so every value drifted) | not declared | D-AL5 |
| U-AL5 | Confidence constants are the legacy rule's, uncalibrated | keep, uncalibrated | D-AL10 |
| U-AL6 | Runtime-environment fields the collectors do not capture (no tool_version, hostname or machine_id) leave AL-3 not assessed and qualify UNCHANGED / CHANGED rather than withhold them | qualify, as Runtime Monitoring owns telemetry sufficiency | D-AL8 |
| U-AL7 | Approved permission modes are not in the registry contract; add approved_permission_modes? | add it | read only when an entry declares it (D-AL5) |

## Shared integration items, kept separate

| # | Item |
|---|---|
| I-AL1 | lifecycle.version_change, lifecycle.model_change, lifecycle.new_machine exist only in project-signal's signal_metrics.py; the port is D-0008's, not this package's |
| I-AL2 | The evaluation and bench worlds carry no tool_version, hostname, model or permission_mode, so AL-3 is FIELD_NOT_CAPTURED there; their worlds are not changed by this package |
| I-AL3 | Central metric deduplication (U-BA1, I-WO2) and enterprise reference data availability (agent registry, allowlists, entitlements) stay open |
