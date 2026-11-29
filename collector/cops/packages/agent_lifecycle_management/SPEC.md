# Agent Lifecycle Management: specification

COP 15 in the build order: Runtime Monitoring, Interaction Discovery, Audit & Traceability, Policy Enforcement,
Anomaly Detection, Resource Management, Classification & Tagging, Risk Mitigation, Incident Response, Recovery &
Resilience, Behavior Analytics, Context & Memory, Workflow Orchestration, Workload Optimization, then Agent Lifecycle
Management. The workbook numbers it 17; the two numberings are independent. Why it comes next: DECISIONS.md "Why this
COP is next" (its two inputs are accepted, and accepted Policy Enforcement and Classification & Tagging already list
it as an input).

`METRICS.yaml` is the contract the runtime reads. This file explains it.

## Behavioural question

- `cops/specs.py` (unchanged): "Has an agent's identity, version, configuration, capability or connectivity changed in
  a way requiring governance attention?"
- Workbook COMPLETE_DELEGATION_DATA row 254 column 2: "Is each agent operating with a valid identity, configuration
  and authorized lifecycle state?"
- Workbook many-to-many mapping row 22: "Has an agent, model, tool or capability changed, and is the change
  authorised and recorded?"

## Questions

| Id | Question (rows 254 to 262) | Answers |
|---|---|---|
| AL-1 | Is the agent's identity known, registered and attributable to the correct organizational context? | REGISTERED, NOT_REGISTERED, ORGANIZATION_MISMATCH |
| AL-2 | Have its capabilities, permissions or available tools changed unexpectedly? | WITHIN_APPROVED, APPROVED_CHANGE, UNAPPROVED_CONFIGURATION |
| AL-3 | Has the agent's machine, runtime environment or connectivity changed in a way that affects its authorized operation? | WITHIN_APPROVED, APPROVED_CHANGE, UNAPPROVED_ENVIRONMENT |
| AL-4 | Is the agent operating in an appropriate lifecycle state, or should it be reviewed, restricted, updated or retired? | none: always INCONCLUSIVE until a lifecycle transition policy exists (D-AL9) |

Every question can be INCONCLUSIVE. UNCHANGED means "no unapproved identity, configuration or environment shown on
the evidence assessed". It is qualified in `cop_specific.unchanged_scope` (the answers, the dimensions not captured,
the lifecycle state not assessed, the NOT_CALCULATED metrics and the unreachable labels) and never claims that the
lifecycle state is appropriate.

## Configuration dimensions

| Dimension | Field | Approved by | Question |
|---|---|---|---|
| mcp_servers | mcp_server | approved_mcp_servers | AL-2 |
| model | model | approved_models | AL-2 |
| permission_mode | permission_mode | approved_permission_modes (in the agent_registry/1 contract, U-AL7; absent is not declared) | AL-2 |
| tool_version | tool_version | approved_versions | AL-3 |
| machine | machine_id, else hostname | approved_devices | AL-3 |

Each is also approved by an approved_changes entry for this agent naming the field and value.

## Metrics (37 registry consumers, 0 code_only)

| Kind | Count | Metrics |
|---|---|---|
| Used | 2 | access.first_seen_mcp (approved thresholds: a new MCP server for this operator), agent_ownership_attribution (the 1/0 fact that the session names an operator) |
| Reported, NO_THRESHOLD | 9 | agent_organizational_mapping_consistency, agent_capability_change_count, agent_permission_drift, agent_mcp_configuration_drift, agent_configuration_change_rate, agent_machine_change_frequency, agent_runtime_environment_drift, agent_connectivity_change_rate, agent_tool_inventory_change |
| Observed, never counted (another COP's classification) | 13 | insights.unattributed, telemetry.turn_linkage, telemetry.lane_linkage, telemetry.unknown_share, interaction.mcp_servers, insights.blocked, insights.no_oversight, interaction.subagent_lanes, telemetry.collector_coverage, telemetry.source_agreement, insights.outside, insights.failed, insights.secrets |
| NOT_CALCULATED | 13 | agent_identity_verification_rate, agent_registration_coverage, agent_unapproved_tool_count, agent_model_compliance, agent_version_compliance, agent_device_compliance, agent_lifecycle_state_compliance, agent_authorization_validity, agent_review_overdue_rate (R); agent_update_required, agent_retirement_eligibility (O); agent_lifecycle_evidence_sufficiency (D); agent_configuration_drift (H, definition to confirm) |

Also NOT_CALCULATED, outside the registry: lifecycle.version_change, lifecycle.model_change, lifecycle.new_machine
(many-to-many row 22; in project-signal only, D-0008), first_last_seen, hook_config_removed (specs missing_metrics).
The package's own comparison of the configuration with the registry is the legacy rule's; it produces no metric value.

## Inputs

- Runtime Monitoring (`specs.SPEC_CONSUMES`): the confidence scale; a verified INSUFFICIENT withholds UNCHANGED.
- Interaction Discovery (`specs.SPEC_CONSUMES`): a verified NEW_ROUTE is recorded as the connectivity change input in
  AL-3, never counted (correlated with AL-2's MCP comparison).
- Case artifact agent_registry (agent_registry/1, METRICS.yaml references): provenance (contract, version,
  effective period, source, provider, approved_by, approved_at), entries and approved changes. Verified against the
  case artifact reference_trust (reference_trust/1); without verified provenance the registry establishes nothing
  (U-AL1). Approved changes count only when verified (U-AL2).
- Case artifact reference_trust (reference_trust/1, D-AL22): the trusted sources and the authorized registry, change
  and policy approvers. No trust configuration existed in this repository before revision 2; this contract is
  proposed for approval (P-AL1).
- Case artifact lifecycle_transition_policy (lifecycle_transition_policy/1, U-AL3): validated and recorded, never
  activated; AL-4 stays INCONCLUSIVE.
- This operator's earlier sessions in the fetched estate (the history of each dimension).
- Memory, through Context & Memory's retrieval contract: agent_profile and route_record, context only.

## Authority

Observe, record and alert (NONE, WATCH, ALERT). The package never registers, quarantines, updates, revokes,
restricts or retires an agent (Sheet1 row 25 lists those actions; they are not in specs.permitted_actions).

## Files

| File | What |
|---|---|
| METRICS.yaml | the contract |
| INTERPRETATION.md | observation and the label |
| CONNECTIONS.md | upstream and downstream |
| MEMORY.md | memory read and write |
| DECISIONS.md | decisions, changed labels, open questions |
| GROUND_TRUTH.yaml | expected outcomes, written before the code |
| harness.py | runs every scenario through the LangGraph runtime |
