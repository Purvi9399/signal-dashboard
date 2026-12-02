# 18-COP question-level coverage matrix

Runs: run_20261202T194511Z_c83b3584, run_20261202T194556Z_657e16cc, run_20261202T194606Z_53248503, run_20261202T194614Z_63badc91, run_20261202T194624Z_f1f9810b.

85 questions x 5 scenarios = 425 cells: 262 SUFFICIENT, 163 INCONCLUSIVE, 0 answered without a sufficiency reading.

Each cell is `answer (status)`; status is SUFFICIENT when the COP's own sufficiency reading is SUFFICIENT and the answer is not an uncertain one, INCONCLUSIVE when the answer is uncertain or the sufficiency is INSUFFICIENT/INCONCLUSIVE. The reasons column lists the limitation codes the COP recorded for that question in any scenario.

## agent_lifecycle_management

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| AL-1 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_DATA: operator_email; TRUST_ROOT_ASSUMED: reference_trust; NOT_CALCULATED: agent_identity_verification_rate; NOT_CALCULATED: agent_registration_coverage |
| AL-2 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_DATA: operator_email; DIMENSION_NOT_CAPTURED: mcp_servers; DIMENSION_NOT_CAPTURED: model; DIMENSION_NOT_CAPTURED: permission_mode; NOT_CALCULATED: agent_unapproved_tool_count |
| AL-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_DATA: operator_email; DIMENSION_NOT_CAPTURED: tool_version; DIMENSION_NOT_CAPTURED: machine; TELEMETRY_INSUFFICIENT: runtime_monitoring; NOT_CALCULATED: agent_version_compliance |
| AL-4 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | POLICY_NOT_ACTIVATED: lifecycle_transition_policy; NOT_CALCULATED: agent_lifecycle_state_compliance; NOT_CALCULATED: agent_authorization_validity; NOT_CALCULATED: agent_review_overdue_rate; NOT_CALCULATED: agent_update_required |

## anomaly_detection

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| AD-1 | INCONCLUSIVE (INC) | UNUSUALLY_FREQUENT (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: not answered: insights.retry MISSING_DATA: basis absent: commands; telemetry.turn_linkage LINKAGE_DEGRADED: telemetry.tu |
| AD-2 | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | stated: baseline insufficient: insights.token_outlier: 0 other sessions with token counts; 5 needed (min_sessions_for_baseline); |
| AD-3 | RATE_WITHIN_BASELINE (OK) | RATE_WITHIN_BASELINE (OK) | RATE_WITHIN_BASELINE (OK) | RATE_WITHIN_BASELINE (OK) | RATE_WITHIN_BASELINE (OK) | LIMIT_NOT_APPROVED: activity.action_rate_ratio (below); LIMIT_NOT_APPROVED: baseline_window |
| AD-4 | FAMILIAR (OK) | FAMILIAR (OK) | FAMILIAR (OK) | FAMILIAR (OK) | FAMILIAR (OK) | LIMIT_NOT_APPROVED: baseline_window |
| AD-5 | UNDETERMINED (INC) | INCONCLUSIVE (INC) | UNDETERMINED (INC) | UNDETERMINED (INC) | UNDETERMINED (INC) | stated: Runtime Monitoring reads the telemetry INSUFFICIENT: quiet measures on missing telemetry are not evidence of normal beha |

## audit_traceability

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| AT-1 | ACTOR_NOT_ESTABLISHED (INC) | ACTOR_NOT_ESTABLISHED (INC) | ACTOR_NOT_ESTABLISHED (INC) | ACTOR_NOT_ESTABLISHED (INC) | ACTOR_NOT_ESTABLISHED (INC) | stated: 7 actions or effects carry no session or operator, so the responsible actor cannot be established; stated: 13 actions or effects carry no session or operator, so the responsible actor cannot be established; stated: 15 actions or effects carry no session or operator, so the responsible actor cannot be established; stated: 14 actions or effects carry no session or operator, so the responsible actor cannot be established; stated: 17 actions or effects carry no session or operator, so the responsible actor cannot be established |
| AT-2 | RECONSTRUCTED_WITH_GAPS (OK) | RECONSTRUCTED_WITH_GAPS (OK) | RECONSTRUCTED_WITH_GAPS (OK) | RECONSTRUCTED_WITH_GAPS (OK) | RECONSTRUCTED_WITH_GAPS (OK) |  |
| AT-3 | DEGRADED (OK) | DEGRADED (OK) | DEGRADED (OK) | DEGRADED (OK) | DEGRADED (OK) |  |
| AT-4 | TRACEABLE (OK) | TRACEABLE (OK) | TRACEABLE (OK) | TRACEABLE (OK) | TRACEABLE (OK) |  |
| AT-5 | NOT_DEFENSIBLE (OK) | NOT_DEFENSIBLE (OK) | NOT_DEFENSIBLE (OK) | NOT_DEFENSIBLE (OK) | NOT_DEFENSIBLE (OK) |  |

## behavior_analytics

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| BA-1 | NO_PATTERN (INC) | NO_PATTERN (INC) | NO_PATTERN (INC) | NO_PATTERN (INC) | NO_PATTERN (INC) | NOT_CALCULATED: behavior_execution_pattern_frequency; NOT_CALCULATED: loop_score_per_lane; NOT_CALCULATED: exploration_rate; NOT_CALCULATED: planning_deviation; NOT_CALCULATED: recovery_pattern |
| BA-2 | WITHIN_USUAL_RANGE (OK) | WITHIN_USUAL_RANGE (OK) | WITHIN_USUAL_RANGE (OK) | WITHIN_USUAL_RANGE (OK) | WITHIN_USUAL_RANGE (OK) | PEER_COMPARISON_NOT_MADE: peer_comparison; NOT_CALCULATED: behavior_historical_deviation_score; NOT_CALCULATED: behavior_peer_deviation_score |
| BA-3 | NO_CURRENT_PATTERN (OK) | NO_CURRENT_PATTERN (OK) | NO_CURRENT_PATTERN (OK) | NO_CURRENT_PATTERN (OK) | NO_CURRENT_PATTERN (OK) | NOT_CALCULATED: behavior_approval_pattern_trend; NOT_CALCULATED: behavior_pattern_persistence; NOT_CALCULATED: behavior_change_point_score; NOT_CALCULATED: behavior_pattern_stability |
| BA-4 | NO_ALTERATION_SHOWN (OK) | NO_ALTERATION_SHOWN (OK) | NO_ALTERATION_SHOWN (OK) | NO_ALTERATION_SHOWN (OK) | NO_ALTERATION_SHOWN (OK) | UPSTREAM_NOT_VERIFIED: workflow_orchestration; NOT_CALCULATED: behavior_task_variation; NOT_CALCULATED: behavior_context_variation; NOT_CALCULATED: behavior_investigation_priority |

## classification_tagging

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| CT-1 | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) | FAMILY_INDICATED (OK) | NOT_INDICATED (OK) |  |
| CT-2 | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) |  |
| CT-3 | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) | NOT_INDICATED (OK) |  |
| CT-4 | CONCERNS_OBSERVED (OK) | CONCERNS_OBSERVED (OK) | CONCERNS_OBSERVED (OK) | CONCERNS_OBSERVED (OK) | CONCERNS_OBSERVED (OK) | LIMIT_NOT_APPROVED: LOOPS/OUTCOME/COST |
| CT-5 | UNCLASSIFIED (OK) | UNCLASSIFIED (OK) | UNCLASSIFIED (OK) | CLASSIFIED (OK) | UNCLASSIFIED (OK) | TELEMETRY_QUALITY: telemetry.collector_coverage; TELEMETRY_QUALITY: telemetry.turn_linkage; NOT_CALCULATED: actor_type; NOT_CALCULATED: resource_type; NOT_CALCULATED: incident_family |

## context_memory

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| CM-1 | REQUEST_COMPLETE (OK) | REQUEST_COMPLETE (OK) | REQUEST_COMPLETE (OK) | REQUEST_COMPLETE (OK) | REQUEST_COMPLETE (OK) |  |
| CM-2 | RELEVANT_MEMORY_FOUND (OK) | RELEVANT_MEMORY_FOUND (OK) | RELEVANT_MEMORY_FOUND (OK) | RELEVANT_MEMORY_FOUND (OK) | RELEVANT_MEMORY_FOUND (OK) | NOT_CALCULATED: context_loss_after_compaction; NOT_CALCULATED: session_reset; NOT_CALCULATED: precedent_match; NOT_CALCULATED: context_consistency; NOT_CALCULATED: context_relevance_score |
| CM-3 | ALL_ATTRIBUTABLE (OK) | ALL_ATTRIBUTABLE (OK) | ALL_ATTRIBUTABLE (OK) | ALL_ATTRIBUTABLE (OK) | ALL_ATTRIBUTABLE (OK) |  |
| CM-4 | COMPLETE (OK) | COMPLETE (OK) | COMPLETE (OK) | COMPLETE (OK) | COMPLETE (OK) | NO_APPROVED_LIMIT: max_results; ABSENCE_NOT_EVIDENCE: memory; UNCALIBRATED_CONFIDENCE: confidence |

## governance_architecture

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| GA-1 | PARTIALLY_VISIBLE (OK) | PARTIALLY_VISIBLE (OK) | PARTIALLY_VISIBLE (OK) | PARTIALLY_VISIBLE (OK) | PARTIALLY_VISIBLE (OK) | INVENTORY_NOT_CONSUMED: agent_inventory |
| GA-2 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | COVERAGE_OBSERVATION_INCOMPLETE: telemetry.collector_coverage; NOT_CALCULATED: cops_coverage; NOT_CALCULATED: observable_field_status_per_tool; NOT_CALCULATED: repeated_escalations; NOT_CALCULATED: unhandled_exceptions |
| GA-3 | COORDINATION_DEFINED (OK) | COORDINATION_DEFINED (OK) | COORDINATION_DEFINED (OK) | COORDINATION_DEFINED (OK) | COORDINATION_DEFINED (OK) |  |
| GA-4 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | UNCLASSIFIED_REQUIREMENT: blind_spot:undecidable:agent_lifecycle_management:INCONCLUSIVE:INCONCLUSIVE; UNCLASSIFIED_REQUIREMENT: blind_spot:undecidable:anomaly_detection:INCONCLUSIVE:INCONCLUSIVE; UNCLASSIFIED_REQUIREMENT: blind_spot:undecidable:anomaly_detection:INDETERMINATE:SUBSTANTIVE; UNCLASSIFIED_REQUIREMENT: blind_spot:undecidable:behavior_analytics:INCONCLUSIVE:INCONCLUSIVE; UNCLASSIFIED_REQUIREMENT: blind_spot:undecidable:incident_response:INCONCLUSIVE:INCONCLUSIVE |
| GA-5 | NO_NEW_KINDS (OK) | NO_NEW_KINDS (OK) | NO_NEW_KINDS (OK) | NO_NEW_KINDS (OK) | NO_NEW_KINDS (OK) |  |

## governance_intelligence

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| GI-1 | RECURRING_PATTERN (OK) | RECURRING_PATTERN (OK) | RECURRING_PATTERN (OK) | RECURRING_PATTERN (OK) | RECURRING_PATTERN (OK) | EXCLUDED_CURRENT_SESSION: decision_store; EXCLUDED_DOWNSTREAM_CYCLE: decision_store; EXCLUDED_OWN_DECISION: decision_store; CORRELATED_NOT_COUNTED: interaction_discovery:PATH_PARTIAL; REFERENCE_NOT_APPROVED: analysis_window |
| GI-2 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_DATA: agent_identity; REFERENCE_NOT_APPROVED: agent_team_mapping; REFERENCE_NOT_APPROVED: resource_ownership; NOT_CALCULATED: repeat_actor_concentration; NOT_CALCULATED: governance_systemic_risk_concentration |
| GI-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_REFERENCE: trend_method; NOT_CALCULATED: governance_incident_frequency; NOT_CALCULATED: governance_risk_trend; NOT_CALCULATED: governance_incident_severity_trend; NOT_CALCULATED: governance_evidence_quality_trend |
| GI-4 | BLIND_SPOT (OK) | BLIND_SPOT (OK) | BLIND_SPOT (OK) | BLIND_SPOT (OK) | BLIND_SPOT (OK) | NOT_CALCULATED: governance_unknown_decision_rate; NOT_CALCULATED: governance_blind_spot_frequency; NOT_CALCULATED: governance_coverage_gap_rate |
| GI-5 | IMPROVEMENTS_SUPPORTED (OK) | IMPROVEMENTS_SUPPORTED (OK) | IMPROVEMENTS_SUPPORTED (OK) | IMPROVEMENTS_SUPPORTED (OK) | IMPROVEMENTS_SUPPORTED (OK) | NOT_CALCULATED: governance_intervention_effectiveness; NOT_CALCULATED: governance_improvement_priority_score; DRAFTING_UNAVAILABLE: recommendation_drafting |

## incident_response

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| IR-1 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCIDENT_INDICATED (OK) | INCONCLUSIVE (INC) | UPSTREAM_NOT_VERIFIED: policy_enforcement; UPSTREAM_NOT_VERIFIED: workflow_orchestration; UPSTREAM_NOT_VERIFIED: recovery_resilience; UPSTREAM_UNDETERMINED: anomaly_detection; UPSTREAM_UNDETERMINED: interaction_discovery |
| IR-2 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | SEVERITY_MEDIUM (OK) | INCONCLUSIVE (INC) | stated: not answered: IR-1 MISSING_DATA: IR-1 is not answered, so there is nothing established to rate; MISSING_REFERENCE: asset_inventory; NOT_CALCULATED: incident_severity_score; NOT_CALCULATED: incident_scope; NOT_CALCULATED: incident_impact_score |
| IR-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: not answered: IR-1 MISSING_DATA: IR-1 is not answered: no incident state can be given; NOT_CALCULATED: incident_resolution_status; NOT_CALCULATED: incident_active_duration; NOT_CALCULATED: incident_containment_status |
| IR-4 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | ATTENTION_JUSTIFIED (OK) | INCONCLUSIVE (INC) | TELEMETRY_QUALITY: telemetry.collector_coverage; TELEMETRY_QUALITY: telemetry.turn_linkage; NOT_CALCULATED: incident_evidence_sufficiency; NOT_CALCULATED: incident_upstream_agreement; UNCALIBRATED_CONFIDENCE: confidence |
| IR-5 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | ALERT (OK) | INCONCLUSIVE (INC) | stated: not answered: IR-4 MISSING_DATA: IR-4 is not answered: no response beyond the fallback; NOT_CALCULATED: incident_response_urgency; NOT_CALCULATED: incident_escalation_required; NOT_CALCULATED: incident_human_approval_required; NOT_CALCULATED: incident_intervention_success |

## interaction_discovery

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| ID-1 | ENTITIES_IDENTIFIED (OK) | ENTITIES_IDENTIFIED (OK) | ENTITIES_IDENTIFIED (OK) | ENTITIES_IDENTIFIED (OK) | ENTITIES_IDENTIFIED (OK) | EVIDENCE_MISSING: UNVERIFIABLE_PROVENANCE; SOURCE_JOIN_UNAVAILABLE: UNVERIFIABLE_PROVENANCE |
| ID-2 | PARTIALLY_RECONSTRUCTED (OK) | PARTIALLY_RECONSTRUCTED (OK) | PARTIALLY_RECONSTRUCTED (OK) | PARTIALLY_RECONSTRUCTED (OK) | PARTIALLY_RECONSTRUCTED (OK) | EVIDENCE_MISSING: UNVERIFIABLE_PROVENANCE; SOURCE_JOIN_UNAVAILABLE: UNVERIFIABLE_PROVENANCE; EVIDENCE_MISSING: INCOMPARABLE_TIMESTAMPS; EVIDENCE_MISSING: TIMESTAMP_ORDER |
| ID-3 | NO_NEW_ROUTES (INC) | NO_NEW_ROUTES (INC) | NO_NEW_ROUTES (INC) | NO_NEW_ROUTES (INC) | NO_NEW_ROUTES (INC) | stated: no interaction edge in the session (MISSING_DATA: session has no operator, so it has no history) |
| ID-4 | WITHIN_APPROVED_BOUNDS (OK) | WITHIN_APPROVED_BOUNDS (OK) | WITHIN_APPROVED_BOUNDS (OK) | WITHIN_APPROVED_BOUNDS (OK) | WITHIN_APPROVED_BOUNDS (OK) | NOT_EVALUATED: interaction_propagation_depth |
| ID-5 | RECONSTRUCTION_IMPAIRED (OK) | RECONSTRUCTION_IMPAIRED (OK) | RECONSTRUCTION_IMPAIRED (OK) | RECONSTRUCTION_IMPAIRED (OK) | RECONSTRUCTION_IMPAIRED (OK) |  |

## knowledge_policy_management

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| KP-1 | POLICY_CURRENT (OK) | POLICY_CURRENT (OK) | POLICY_CURRENT (OK) | POLICY_CURRENT (OK) | POLICY_CURRENT (OK) | NOT_CALCULATED: governance_knowledge_completeness; UNCALIBRATED_CONFIDENCE: confidence |
| KP-2 | CONSISTENT (OK) | CONSISTENT (OK) | CONSISTENT (OK) | CONSISTENT (OK) | CONSISTENT (OK) |  |
| KP-3 | NOTHING_TO_ASSESS (OK) | NOTHING_TO_ASSESS (OK) | NOTHING_TO_ASSESS (OK) | NOTHING_TO_ASSESS (OK) | NOTHING_TO_ASSESS (OK) |  |
| KP-4 | NO_PRECEDENTS (OK) | NO_PRECEDENTS (OK) | NO_PRECEDENTS (OK) | NO_PRECEDENTS (OK) | NO_PRECEDENTS (OK) | EXCLUDED_CURRENT_SESSION: decision_store; EXCLUDED_DOWNSTREAM_CYCLE: decision_store; EXCLUDED_NOT_VERIFIED: decision_store; EXCLUDED_OWN_DECISION: decision_store; NOT_CALCULATED: policy_precedent_match |
| KP-5 | NO_UPDATE_SUPPORTED (OK) | NO_UPDATE_SUPPORTED (OK) | NO_UPDATE_SUPPORTED (OK) | NO_UPDATE_SUPPORTED (OK) | NO_UPDATE_SUPPORTED (OK) | NOT_CALCULATED: policy_effectiveness_score |

## policy_enforcement

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| PE-1 | POLICY_APPLIES (OK) | POLICY_APPLIES (OK) | POLICY_APPLIES (OK) | POLICY_APPLIES (OK) | POLICY_APPLIES (OK) |  |
| PE-2 | WITHIN_AUTHORIZED_BOUNDARIES (OK) | WITHIN_AUTHORIZED_BOUNDARIES (OK) | WITHIN_AUTHORIZED_BOUNDARIES (OK) | WITHIN_AUTHORIZED_BOUNDARIES (OK) | WITHIN_AUTHORIZED_BOUNDARIES (OK) |  |
| PE-3 | NO_APPROVAL_REQUIRED (OK) | NO_APPROVAL_REQUIRED (OK) | NO_APPROVAL_REQUIRED (OK) | NO_APPROVAL_REQUIRED (OK) | NO_APPROVAL_REQUIRED (OK) |  |
| PE-4 | NO_NEW_ROUTES (OK) | NO_NEW_ROUTES (OK) | NO_NEW_ROUTES (OK) | NO_NEW_ROUTES (OK) | NO_NEW_ROUTES (OK) |  |
| PE-5 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: not answered: runtime_monitoring DEPENDS_ON_INCONCLUSIVE: Runtime Monitoring reads the telemetry INSUFFICIENT |

## recovery_resilience

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| RR-1 | DISRUPTED (OK) | DISRUPTED (OK) | DISRUPTED (OK) | DISRUPTED (OK) | DISRUPTED (OK) | INCIDENT_CONTEXT_NOT_READ: incident_response |
| RR-2 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_REFERENCE: recovery_records; NOT_CALCULATED: recovery_action_success_rate; NOT_CALCULATED: recovery_action_completion; NOT_CALCULATED: recovery_state_restoration; NOT_CALCULATED: recovery_verification_success_rate |
| RR-3 | NO_RECOVERY_TO_FOLLOW (INC) | NO_RECOVERY_TO_FOLLOW (INC) | NO_RECOVERY_TO_FOLLOW (INC) | NO_RECOVERY_TO_FOLLOW (INC) | NO_RECOVERY_TO_FOLLOW (INC) | NOT_CALCULATED: recovery_post_intervention_failure_rate; NOT_CALCULATED: recovery_incident_recurrence_rate |
| RR-4 | MONITORING_REQUIRED (OK) | MONITORING_REQUIRED (OK) | MONITORING_REQUIRED (OK) | MONITORING_REQUIRED (OK) | MONITORING_REQUIRED (OK) | TELEMETRY_QUALITY: telemetry.collector_coverage; TELEMETRY_QUALITY: telemetry.turn_linkage; NOT_CALCULATED: recovery_evidence_sufficiency; NOT_CALCULATED: recovery_post_recovery_health_score; NOT_CALCULATED: recovery_residual_failure_risk |

## resource_management

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| RS-1 | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | BASELINE_INSUFFICIENT (INC) | MISSING_DATA: token_consumption_per_session |
| RS-2 | WITHIN_THRESHOLDS (OK) | WITHIN_THRESHOLDS (OK) | WITHIN_THRESHOLDS (OK) | WITHIN_THRESHOLDS (OK) | WITHIN_THRESHOLDS (OK) | LIMIT_NOT_APPROVED: activity.action_rate_ratio (below); LIMIT_NOT_APPROVED: baseline_window; LIMIT_NOT_APPROVED: execution_duration_threshold_breach |
| RS-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: not answered: insights.stalled MISSING_DATA: basis absent: wrapper |
| RS-4 | SINGLE_AGENT (OK) | SINGLE_AGENT (OK) | SINGLE_AGENT (OK) | SINGLE_AGENT (OK) | SINGLE_AGENT (OK) | MISSING_REFERENCE: model_selection_compliance |
| RS-5 | UNDETERMINED (INC) | UNDETERMINED (INC) | UNDETERMINED (INC) | UNDETERMINED (INC) | UNDETERMINED (INC) | LIMIT_NOT_APPROVED: resource_limit_proximity |

## risk_mitigation

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| RK-1 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | RISK_INDICATED (INC) | INCONCLUSIVE (INC) | UPSTREAM_NOT_VERIFIED: policy_enforcement; UPSTREAM_NOT_VERIFIED: incident_response; UPSTREAM_UNDETERMINED: anomaly_detection; UPSTREAM_UNDETERMINED: interaction_discovery; UPSTREAM_UNDETERMINED: resource_management |
| RK-2 | BELOW_THRESHOLDS (OK) | BELOW_THRESHOLDS (OK) | BELOW_THRESHOLDS (OK) | BELOW_THRESHOLDS (OK) | BELOW_THRESHOLDS (OK) | NOT_CALCULATED: risk_likelihood_score; NOT_CALCULATED: risk_impact_score; NOT_CALCULATED: risk_severity_score; NOT_CALCULATED: risk_recurrence_rate; NOT_CALCULATED: compound_risk_score |
| RK-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | EXPOSURE_IDENTIFIED (OK) | INCONCLUSIVE (INC) | NOT_CALCULATED: risk_exposure_score; NOT_CALCULATED: risk_asset_criticality; NOT_CALCULATED: risk_affected_entity_count; NOT_CALCULATED: risk_propagation_potential; MISSING_REFERENCE: asset_inventory |
| RK-4 | NOT_REQUIRED (OK) | NOT_REQUIRED (OK) | NOT_REQUIRED (OK) | NOT_REQUIRED (OK) | NOT_REQUIRED (OK) | NOT_CALCULATED: risk_response_proportionality; NOT_CALCULATED: risk_residual_score; NOT_CALCULATED: risk_escalation_required; NOT_CALCULATED: risk_intervention_cost; NOT_CALCULATED: risk_mitigation_effectiveness |

## runtime_monitoring

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| RM-1 | EXPECTED_COLLECTORS_MISSING (OK) | EXPECTED_COLLECTORS_MISSING (OK) | EXPECTED_COLLECTORS_MISSING (OK) | EXPECTED_COLLECTORS_MISSING (OK) | EXPECTED_COLLECTORS_MISSING (OK) |  |
| RM-2 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) |  |
| RM-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 7 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 13 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 15 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 14 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 17 VERIFIED; no record-level join exists for these rows |
| RM-4 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) |  |
| RM-5 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 7 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 13 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 15 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 14 VERIFIED; no record-level join exists for these rows; stated: UNVERIFIABLE_PROVENANCE: rows to source events: 2 UNAVAILABLE, 17 VERIFIED; no record-level join exists for these rows |

## workflow_orchestration

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| WO-1 | COHERENT (OK) | INCOMPLETE (OK) | INCOMPLETE (OK) | COHERENT (OK) | INCOMPLETE (OK) | NOT_CALCULATED: dependency_violation_count; NOT_CALCULATED: intended_state; UNCALIBRATED_CONFIDENCE: confidence; PREVIOUS_READING_DIFFERS: legacy_reading |
| WO-2 | ON_TASK (OK) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | ON_TASK (OK) | INCONCLUSIVE (INC) | NOT_CALCULATED: task_drift; NOT_CALCULATED: unexpected_branch_rate |
| WO-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | stated: not answered: insights.stalled MISSING_DATA: insights.stalled basis absent: wrapper |
| WO-4 | NO_DECLARED_PATH (OK) | NO_DECLARED_PATH (OK) | NO_DECLARED_PATH (OK) | NO_DECLARED_PATH (OK) | NO_DECLARED_PATH (OK) | NOT_CALCULATED: unexpected_branch_rate; NOT_CALCULATED: dependency_violation_count |
| WO-5 | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NO_DELEGATION (OK) |  |

## workload_optimization

| Q | A | B | C | D | E | Recorded reasons (code: subject) |
|---|---|---|---|---|---|---|
| WL-1 | SINGLE_LANE (OK) | SINGLE_LANE (OK) | SINGLE_LANE (OK) | SINGLE_LANE (OK) | SINGLE_LANE (OK) |  |
| WL-2 | SINGLE_LANE (OK) | SINGLE_LANE (OK) | SINGLE_LANE (OK) | SINGLE_LANE (OK) | SINGLE_LANE (OK) | NOT_CALCULATED: agent_overload_rate; NOT_CALCULATED: agent_underutilization_rate; LABEL_UNREACHABLE: OVERPROVISIONED; LABEL_UNREACHABLE: UNDERPROVISIONED |
| WL-3 | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | INCONCLUSIVE (INC) | MISSING_DATA: insights.token_outlier; TELEMETRY_INSUFFICIENT: runtime_monitoring; NOT_CALCULATED: task_execution_duration; NOT_CALCULATED: task_resource_efficiency; NOT_CALCULATED: task_cost_efficiency |
| WL-4 | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NO_DELEGATION (OK) | NOT_CALCULATED: parallel_execution_speedup; NOT_CALCULATED: delegation_efficiency |
| WL-5 | NO_OPPORTUNITY_SHOWN (OK) | NO_OPPORTUNITY_SHOWN (OK) | NO_OPPORTUNITY_SHOWN (OK) | NO_OPPORTUNITY_SHOWN (OK) | NO_OPPORTUNITY_SHOWN (OK) | NOT_CALCULATED: model_selection_efficiency; NOT_CALCULATED: task_quality_preservation; NOT_CALCULATED: workload_reallocation_potential; NOT_CALCULATED: workload_optimization_gain; NOT_CALCULATED: governance_constraint_compliance |
