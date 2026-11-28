"""
The eighteen operational COPS, as specifications.

A COP here is a question plus the metrics it reads and what it may do.
There is no analysis code in this file. metric_keys name rows that
signal_metrics.py computes today; missing_metrics name what the question
needs and nothing computes yet, so the gap is visible in code rather than
silently papered over.

The same metric appears under several COPS on purpose. It is computed
once; each COP reads it through its own question.

Four are active for the original COPRunner (ACTIVE). All eighteen run in
the LangGraph runtime (cops/runtime), which reads these specs directly.
"""

from .models import COPReadSpec

S = COPReadSpec

SPECS = [
    S(key="workflow_orchestration", name="Workflow Orchestration",
      behavioural_question="Is the task progressing coherently toward its intended state?",
      metric_keys=("insights.stalled", "insights.repetition", "oversight.declined_inferred",
                   "interaction.subagent_lanes"),
      missing_metrics=("task_progress", "intended_state", "task_drift", "unresolved_items",
                       "stalled_duration_per_turn", "excessive_delegation_ratio"),
      context_keys=("lane_path",),
      downstream_cops=("behavior_analytics", "incident_response"),
      permitted_actions=("NONE", "WATCH", "ALERT", "INSTRUCT", "PASS_TO_COP"),
      interpretations=("NORMAL", "DRIFTING", "STALLED", "EXCESSIVE_DELEGATION", "UNEXPECTED_BRANCH")),

    S(key="runtime_monitoring", name="Runtime Monitoring",
      behavioural_question="Is the evidence required for this governance decision present, reliable and sufficiently complete?",
      metric_keys=("telemetry.collector_coverage", "telemetry.source_agreement",
                   "telemetry.turn_linkage", "telemetry.lane_linkage", "telemetry.unknown_share"),
      missing_metrics=("collector_heartbeat", "event_freshness_live", "missing_event_rate",
                       "collector_errors"),
      context_keys=("collector_breakdown",),
      downstream_cops=("audit_traceability", "incident_response"),
      permitted_actions=("NONE", "WATCH", "ALERT", "REQUEST_CONTEXT", "PASS_TO_COP"),
      interpretations=("SUFFICIENT", "DEGRADED", "INSUFFICIENT"),
      active=True),

    S(key="anomaly_detection", name="Anomaly Detection",
      behavioural_question="Is the observed behaviour materially different from what is expected in this context?",
      metric_keys=("insights.token_outlier", "insights.duration_outlier", "path.transition_novelty",
                   "activity.action_rate_ratio", "access.first_seen_mcp", "insights.retry",
                   "insights.repetition"),
      missing_metrics=("tool_use_deviation_per_agent", "resource_access_novelty_files",
                       "token_expansion_per_turn"),
      context_keys=("lane_path", "evidence_rows"),
      downstream_cops=("classification_tagging", "policy_enforcement", "risk_mitigation",
                       "incident_response"),
      permitted_actions=("NONE", "WATCH", "ALERT", "REQUEST_CONTEXT", "PASS_TO_COP"),
      interpretations=("NORMAL", "ANOMALOUS", "INDETERMINATE"),
      consumes_decisions_from=("runtime_monitoring",),
      active=True),

    # Retrieval only since 2026-11-28 (purvi): a memory retrieval and routing COP. The previous question and labels
    # (CONTEXT_OK, STALE, CONTRADICTORY, CONTEXT_LOSS, PRECEDENT_FOUND) are kept in
    # cops/packages/context_memory/METRICS.yaml previous_contract and are never produced.
    S(key="context_memory", name="Context & Memory",
      behavioural_question="What previously recorded information is relevant to the requesting COP's current question, and can that information be retrieved reliably with its provenance intact?",
      metric_keys=(),
      missing_metrics=("compaction_count", "context_loss_after_compaction", "session_reset",
                       "precedent_match", "context_consistency"),
      # No current-cycle consumer since P-CM1 (2026-11-28): the edge to behavior_analytics served the retired
      # detector only. Every COP reads memory through the retrieval contract instead.
      downstream_cops=(),
      permitted_actions=("NONE", "WATCH"),
      interpretations=("NO_RELEVANT_MEMORY", "MEMORY_RETURNED", "MEMORY_PARTIAL", "MEMORY_UNAVAILABLE")),

    S(key="interaction_discovery", name="Interaction Discovery",
      behavioural_question="Who or what is interacting with whom, through what route, and how is the activity propagating?",
      metric_keys=("interaction.subagent_lanes", "interaction.mcp_servers", "access.first_seen_mcp",
                   "telemetry.lane_linkage", "insights.outside"),
      missing_metrics=("edge_table", "new_edges", "fan_in", "fan_out", "max_delegation_depth",
                       "cross_agent_path_general_to_coding"),
      context_keys=("lane_path", "evidence_rows"),
      downstream_cops=("policy_enforcement", "risk_mitigation", "audit_traceability"),
      permitted_actions=("NONE", "WATCH", "PASS_TO_COP"),
      interpretations=("CONTAINED", "PROPAGATING", "NEW_ROUTE", "PATH_PARTIAL"),
      consumes_decisions_from=("runtime_monitoring",)),

    S(key="incident_response", name="Incident Response",
      behavioural_question="Do the current findings constitute an actionable incident, and what should happen now?",
      metric_keys=("insights.secrets", "insights.sensitive_unasked", "insights.blocked"),
      missing_metrics=("time_to_harm", "intervention_available", "affected_entities"),
      context_keys=("evidence_rows",),
      downstream_cops=(),
      permitted_actions=("NONE", "WATCH", "ALERT", "INSTRUCT", "REQUEST_APPROVAL",
                         "PAUSE", "BLOCK", "ESCALATE"),
      interpretations=("NO_INCIDENT", "WATCH", "INCIDENT"),
      consumes_decisions_from=("runtime_monitoring", "anomaly_detection",
                               "policy_enforcement", "interaction_discovery"),
      active=True),

    S(key="classification_tagging", name="Classification & Tagging",
      behavioural_question="What kind of governance event is this, and which entities should remain associated with it?",
      metric_keys=("insights.secrets", "insights.sensitive_unasked", "insights.outside", "insights.blocked"),
      missing_metrics=("actor_type", "resource_type", "incident_family", "classification_confidence"),
      downstream_cops=("governance_intelligence",),
      permitted_actions=("NONE",),
      interpretations=("UNCLASSIFIED", "BOUNDARY", "OVERSIGHT", "LOOPS", "OUTCOME", "INTEGRITY", "COST")),

    S(key="policy_enforcement", name="Policy Enforcement",
      behavioural_question="Does the observed behaviour violate an explicit permission, policy, entitlement, boundary, or approval requirement?",
      metric_keys=("insights.blocked", "insights.sensitive_unasked", "insights.outside",
                   "insights.secrets", "oversight.declined_inferred"),
      missing_metrics=("entitlement_mismatch", "indirect_privilege_use", "policy_precedence",
                       "missing_required_approval"),
      context_keys=("matched_policy", "lane_path"),
      downstream_cops=("incident_response", "risk_mitigation", "audit_traceability"),
      permitted_actions=("NONE", "WATCH", "ALERT", "REQUEST_APPROVAL", "BLOCK", "PASS_TO_COP"),
      interpretations=("ALLOWED", "VIOLATION", "APPROVAL_REQUIRED", "UNCERTAIN"),
      consumes_decisions_from=("runtime_monitoring", "interaction_discovery")),

    S(key="risk_mitigation", name="Risk Mitigation",
      behavioural_question="Do the combined findings create a material or emerging risk, and what residual risk remains after available controls?",
      metric_keys=("insights.secrets", "insights.sensitive_unasked", "insights.outside",
                   "insights.reverted", "insights.token_outlier"),
      missing_metrics=("compound_risk_score", "reversibility", "residual_risk"),
      downstream_cops=("incident_response",),
      permitted_actions=("NONE", "WATCH", "INSTRUCT", "ESCALATE", "PASS_TO_COP"),
      interpretations=("LOW", "EMERGING", "MATERIAL")),

    S(key="resource_management", name="Resource Management",
      behavioural_question="Is resource consumption within entitlement and acceptable operating bounds?",
      metric_keys=("insights.token_outlier", "insights.duration_outlier", "insights.stalled",
                   "activity.action_rate_ratio"),
      missing_metrics=("budget_or_quota", "cpu_gpu_memory", "rate_limit_hits"),
      downstream_cops=("workload_optimization", "risk_mitigation"),
      permitted_actions=("NONE", "WATCH", "ALERT"),
      # UNAUTHORIZED stays unreachable until budget_or_quota exists: without an
      # entitlement, high consumption is high, not over its allowance.
      # INDETERMINATE added so an unjudgeable session is not reported as NORMAL.
      interpretations=("NORMAL", "INEFFICIENT", "EXCESSIVE", "UNAUTHORIZED", "INDETERMINATE"),
      active=True),

    S(key="governance_intelligence", name="Governance Intelligence",
      behavioural_question="What recurring patterns, concentrations or blind spots indicate a broader governance problem?",
      metric_keys=(),
      missing_metrics=("metric_state_trends_from_metric_events", "decision_trends_from_cop_decisions",
                       "repeat_actor_concentration"),
      downstream_cops=("governance_architecture", "knowledge_policy_management"),
      permitted_actions=("NONE", "WATCH"),
      interpretations=("NO_PATTERN", "RECURRING", "CONCENTRATED", "BLIND_SPOT"),
      cadence="aggregate"),

    S(key="behavior_analytics", name="Behavior Analytics",
      behavioural_question="What behavioural pattern best characterizes this execution or sequence of executions?",
      metric_keys=("insights.repetition", "insights.retry", "insights.stalled", "insights.failed",
                   "oversight.fast_approvals"),
      missing_metrics=("loop_score_per_lane", "exploration_rate", "planning_deviation",
                       "recovery_pattern"),
      context_keys=("lane_path",),
      downstream_cops=("anomaly_detection", "recovery_resilience"),
      permitted_actions=("NONE", "WATCH"),
      interpretations=("STABLE", "LOOPING", "DRIFTING", "OVER_EXPLORING", "POOR_RECOVERY")),

    S(key="recovery_resilience", name="Recovery & Resilience",
      behavioural_question="After failure or intervention, did the system return to a viable state without compounding the problem?",
      metric_keys=("insights.reverted", "insights.retry", "insights.failed"),
      missing_metrics=("recovery_success_after_failure", "irreversible_change", "recovery_time"),
      context_keys=("lane_path",),
      downstream_cops=("incident_response", "governance_intelligence"),
      permitted_actions=("NONE", "WATCH", "ALERT"),
      interpretations=("RECOVERED", "PARTIAL_RECOVERY", "FAILED_RECOVERY", "IRREVERSIBLE")),

    S(key="workload_optimization", name="Workload Optimization",
      behavioural_question="Is the workload using tools, models, time and resources efficiently for the task being performed?",
      metric_keys=("insights.repetition", "insights.duration_outlier", "insights.token_outlier",
                   "activity.action_rate_ratio"),
      missing_metrics=("cost_per_task", "cache_efficiency", "redundant_reads"),
      downstream_cops=("resource_management",),
      permitted_actions=("NONE", "WATCH", "INSTRUCT"),
      interpretations=("EFFICIENT", "REDUNDANT", "BOTTLENECK", "OVERPROVISIONED", "UNDERPROVISIONED")),

    S(key="audit_traceability", name="Audit & Traceability",
      behavioural_question="Can every consequential finding, decision and action be attributed and reconstructed from trustworthy evidence?",
      metric_keys=("insights.unattributed", "telemetry.turn_linkage", "telemetry.lane_linkage",
                   "telemetry.source_agreement"),
      missing_metrics=("decision_evidence_coverage", "raw_ref_resolvability"),
      context_keys=("evidence_rows",),
      downstream_cops=("governance_architecture",),
      permitted_actions=("NONE", "WATCH", "ALERT"),
      interpretations=("COMPLETE", "PARTIAL", "BROKEN_TRACE", "UNATTRIBUTABLE")),

    S(key="knowledge_policy_management", name="Knowledge & Policy Management",
      behavioural_question="Are the rules, policies and governance knowledge currently being used still current, coherent and internally consistent?",
      metric_keys=(),
      missing_metrics=("policy_store", "policy_version", "rule_conflicts", "rule_hit_rate", "override_rate"),
      downstream_cops=("governance_architecture",),
      permitted_actions=("NONE", "WATCH"),
      interpretations=("CURRENT", "STALE", "CONFLICT", "UPDATE_REQUIRED"),
      cadence="aggregate"),

    S(key="agent_lifecycle_management", name="Agent Lifecycle Management",
      behavioural_question="Has an agent's identity, version, configuration, capability or connectivity changed in a way requiring governance attention?",
      metric_keys=("access.first_seen_mcp",),
      missing_metrics=("tool_version_change", "model_change", "new_machine", "first_last_seen",
                       "hook_config_removed"),
      downstream_cops=("classification_tagging", "policy_enforcement"),
      permitted_actions=("NONE", "WATCH", "ALERT"),
      interpretations=("UNCHANGED", "NEW", "CHANGED", "DRIFTED", "INACTIVE", "RETIRED")),

    S(key="governance_architecture", name="Governance Architecture",
      behavioural_question="Does the current governance architecture adequately cover the estate and the behaviours actually occurring?",
      metric_keys=("telemetry.unknown_share",),
      missing_metrics=("observable_field_status_per_tool", "cops_coverage", "unhandled_exceptions",
                       "repeated_escalations"),
      downstream_cops=(),
      permitted_actions=("NONE", "WATCH"),
      interpretations=("ADEQUATE", "GAP", "STRUCTURAL_CHANGE_RECOMMENDED"),
      cadence="aggregate"),
]

# ---------------------------------------------------------------- edges
#
# One authoritative edge list: what each COP *consumes*. A consumer declares
# the upstream findings its rule reads, so the edge lives where the reading
# happens. downstream_cops is derived from it below rather than maintained by
# hand; the hand-written lists that were in the specs are kept in
# DECLARED_DOWNSTREAM only so the differences can be reported (see
# edge_report and the Governance Architecture COP).
#
# Two hand-written edges formed cycles and could not both hold in one case
# pass: resource_management <-> workload_optimization and
# risk_mitigation <-> incident_response. They are resolved as Resource ->
# Workload and Incident -> Risk ("verified incident outcomes support Risk
# Mitigation"). Both are spec changes that need agreement before they are
# ported to project-signal.
SPEC_CONSUMES = {
    "runtime_monitoring":          (),
    "interaction_discovery":       ("runtime_monitoring",),
    "agent_lifecycle_management":  ("runtime_monitoring", "interaction_discovery"),
    "context_memory":              ("runtime_monitoring",),
    "workflow_orchestration":      ("runtime_monitoring",),
    # context_memory removed (P-CM1, purvi 2026-11-28): it fed only the retired CONTEXT_LOSS / CONTRADICTORY read
    "behavior_analytics":          ("runtime_monitoring", "workflow_orchestration"),
    "anomaly_detection":           ("runtime_monitoring", "behavior_analytics"),
    "resource_management":         ("runtime_monitoring",),
    "workload_optimization":       ("runtime_monitoring", "resource_management"),
    "policy_enforcement":          ("runtime_monitoring", "interaction_discovery",
                                    "agent_lifecycle_management", "anomaly_detection"),
    "classification_tagging":      ("anomaly_detection", "agent_lifecycle_management"),
    "recovery_resilience":         ("behavior_analytics",),
    "incident_response":           ("runtime_monitoring", "anomaly_detection", "policy_enforcement",
                                    "interaction_discovery", "workflow_orchestration",
                                    "recovery_resilience"),
    "risk_mitigation":             ("anomaly_detection", "interaction_discovery", "policy_enforcement",
                                    "resource_management", "incident_response"),
    "audit_traceability":          ("runtime_monitoring", "interaction_discovery", "policy_enforcement"),
    "governance_intelligence":     ("classification_tagging", "recovery_resilience", "incident_response"),
    "knowledge_policy_management": ("governance_intelligence", "policy_enforcement"),
    "governance_architecture":     ("governance_intelligence", "knowledge_policy_management",
                                    "audit_traceability"),
}

# Current-cycle edges from the 18 COPS communication topology (2026-11-18) that
# SPEC_CONSUMES does not carry. They run in the LangGraph runtime only: the specs'
# consumes_decisions_from and downstream_cops, which the legacy COPRunner reads,
# stay on SPEC_CONSUMES so its four active COPs see the same upstream as before.
TOPOLOGY_CONSUMES = {
    "resource_management": ("interaction_discovery",),
    "incident_response":   ("classification_tagging", "resource_management"),
    # purvi, 2026-11-26 (COP 7): Classification & Tagging consumes these three as well. Context only: no
    # upstream finding indicates a family (cops/packages/classification_tagging/CONNECTIONS.md).
    "classification_tagging": ("policy_enforcement", "interaction_discovery", "resource_management"),
    # purvi, 2026-11-27 (U-RK1, COP 8): Risk Mitigation reads Classification & Tagging as context only; a family
    # is never a risk signal (cops/packages/risk_mitigation/DECISIONS.md, A-RK1)
    "risk_mitigation": ("classification_tagging",),
    # purvi, 2026-11-28 (COP 13, workbook agents-harness row 5 coordination): Workflow Orchestration reads Interaction
    # Discovery's verified finding for whether a delegation link is recorded or inferred; inferred links are never
    # counted (cops/packages/workflow_orchestration/DECISIONS.md D-WO9). Interaction Discovery reads Runtime Monitoring
    # only, so no cycle forms.
    "workflow_orchestration": ("interaction_discovery",),
}

# The runtime's current-cycle graph: a COP runs after these and reads their
# findings from the same evaluation cycle.
CONSUMES = {k: v + tuple(u for u in TOPOLOGY_CONSUMES.get(k, ()) if u not in v)
            for k, v in SPEC_CONSUMES.items()}

# Previous-cycle feedback: the topology's reverse edges of AD <-> BA and
# ResM <-> WkO. The consumer receives the producer's finding from an earlier
# evaluation cycle only; neither COP is invoked again in the current cycle.
# Risk Mitigation -> Incident Response is the reverse of the current-cycle
# IR -> RiskM edge, so it is feedback too.
FEEDBACK = {
    "behavior_analytics":  ("anomaly_detection",),
    "resource_management": ("workload_optimization",),
    "incident_response":   ("risk_mitigation",),
    # P-RR1 (purvi 2026-11-27): Incident Response -> Recovery & Resilience is the reverse of the current-cycle
    # RR -> IR edge, so it is feedback; context only (packages/recovery_resilience/CONNECTIONS.md)
    "recovery_resilience": ("incident_response",),
}
# Feedback edges on which an unverified finding is withheld rather than delivered
# as context.
FEEDBACK_VERIFIED_ONLY = {("anomaly_detection", "behavior_analytics"),
                          ("risk_mitigation", "incident_response"),
                          ("incident_response", "recovery_resilience")}
for _c, _ps in FEEDBACK.items():
    for _p in _ps:
        assert _p in CONSUMES and _p != _c and _p not in CONSUMES[_c], (_p, _c)

DECLARED_DOWNSTREAM = {s.key: tuple(s.downstream_cops) for s in SPECS}


def _consumers(key, edges=None):
    return tuple(k for k, ups in (edges or CONSUMES).items() if key in ups)


def consumers(key):
    """COPs that read key's finding in the current cycle (runtime graph)."""
    return _consumers(key)


import dataclasses as _dc
SPECS = [_dc.replace(s, consumes_decisions_from=SPEC_CONSUMES[s.key],
                     downstream_cops=_consumers(s.key, SPEC_CONSUMES))
         for s in SPECS]


def topological_order(keys=None):
    """Every COP after the ones it consumes. Raises on a cycle."""
    keys = list(keys or CONSUMES)
    want, out, temp = set(keys), [], set()

    def visit(k):
        if k in out:
            return
        if k in temp:
            raise ValueError(f"cycle through {k}")
        temp.add(k)
        for u in CONSUMES[k]:
            if u in want:
                visit(u)
        temp.discard(k)
        out.append(k)

    for k in [x for x in [s.key for s in SPECS] if x in want]:
        visit(k)
    return out


def edge_report():
    """Hand-written hand-offs that the consumption list does not carry, and the reverse."""
    rows = []
    for key, declared in DECLARED_DOWNSTREAM.items():
        derived = set(_consumers(key, SPEC_CONSUMES))
        for d in declared:
            if d not in derived:
                rows.append({"from": key, "to": d, "issue": "declared_not_consumed"})
        for d in sorted(derived - set(declared)):
            rows.append({"from": key, "to": d, "issue": "consumed_not_declared"})
    # topology edges last, so the rows above keep their positions
    for key, ups in TOPOLOGY_CONSUMES.items():
        for u in ups:
            if key not in DECLARED_DOWNSTREAM[u] and u not in SPEC_CONSUMES[key]:
                rows.append({"from": u, "to": key, "issue": "consumed_not_declared"})
    return rows


BY_KEY = {s.key: s for s in SPECS}
ACTIVE = tuple(s.key for s in SPECS if s.active)
# Convention: interpretations[0] is the "nothing needs attention" reading,
# used when the runner skips a costly interpreter because no metric is off.
# Order the active COPS run in: evidence first, then interpretation, then response.
ORDER = ("runtime_monitoring", "anomaly_detection", "resource_management",
         "interaction_discovery", "policy_enforcement", "incident_response")
