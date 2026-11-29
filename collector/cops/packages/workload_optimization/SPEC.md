# Workload Optimization: specification

COP 14 in the build order: Runtime Monitoring, Interaction Discovery, Audit & Traceability, Policy Enforcement,
Anomaly Detection, Resource Management, Classification & Tagging, Risk Mitigation, Incident Response, Recovery &
Resilience, Behavior Analytics, Context & Memory, Workflow Orchestration, then Workload Optimization. The workbook
also numbers it 14 ("14. Workload Optimization"); the two numberings are independent and the build order is
recorded apart from it.

`METRICS.yaml` is the contract the runtime reads. This file explains it.

## Behavioural question

- `cops/specs.py` (unchanged): "Is the workload using tools, models, time and resources efficiently for the task
  being performed?"
- Workbook COMPLETE_DELEGATION_DATA row 210 column 2: "Is work being distributed and executed efficiently across
  available agents and resources?"
- Workbook many-to-many mapping row 19: "Is work being performed efficiently without unnecessary repetition or
  resource use?"

## Questions

| Id | Question (rows 210 to 218) | Answers |
|---|---|---|
| WL-1 | Is workload distributed appropriately across agents, models and available resources? | SINGLE_LANE |
| WL-2 | Are some agents overloaded while others are underutilized? | SINGLE_LANE |
| WL-3 | Are tasks taking longer or consuming more resources than comparable tasks? | WITHIN_COMPARABLE, ABOVE_ESTATE_ONLY, COMPLEXITY_EXPLAINED |
| WL-4 | Is parallel execution or delegation improving performance, or introducing unnecessary overhead? | NO_DELEGATION |
| WL-5 | Could workload allocation, model selection or execution scheduling be improved without compromising task quality or governance requirements? | REDUNDANT_WORK, NO_OPPORTUNITY_SHOWN |

Every question can also be INCONCLUSIVE. COMPLEXITY_EXPLAINED comes only from a verified model interpretation that
cites attributable task evidence (D-WL8, D-WL20). With more than one agent lane WL-1, WL-2 and WL-4 are
INCONCLUSIVE: allocation, overload and provisioning stay unclassified until a validated agent_capacity reference and
an approved classification rule exist (D-WL22), and delegation comparisons are deferred until comparable execution
baselines exist (D-WL23).

EFFICIENT means "no inefficiency shown on the evidence assessed". It is qualified in `cop_specific.efficient_scope`
(the five answers, the NOT_CALCULATED metrics, the unreachable labels and the opportunities not assessed) and never
implies that every optimization opportunity was ruled out (D-WL25).

## The five evaluations purvi asked for

| Evaluation | Where | What is decided |
|---|---|---|
| Allocation | WL-1, WL-5 | reported; no allocation reference, so never judged. No reallocation is proposed |
| Distribution | WL-1, WL-2 | reported per lane (NO_THRESHOLD); unequal lanes are never inefficient by themselves |
| Execution efficiency | WL-3 | like-for-like against the session's own task class (AD's accepted class-peer method) |
| Unnecessary consumption | WL-5 | unchanged repeats over distinct undisputed events, judged on insights.repetition's thresholds |
| Opportunities | WL-5 | only an unchanged repeat that produced no new information is an opportunity (REDUNDANT_WORK). It is validated by the independent verifier. Model selection, scheduling and reallocation are NOT_CALCULATED |

## Metrics (39 registry consumers, 0 code_only)

| Kind | Count | Metrics |
|---|---|---|
| Used (approved thresholds) | 4 | interaction.subagent_lanes (lane presence), insights.token_outlier and activity.action_rate_ratio (re-read against same-class peers), insights.repetition (thresholds judge the WL-5 recount) |
| Observed, never counted (another COP's classification) | 10 | interaction.mcp_servers, insights.stalled, insights.duration_outlier, telemetry.collector_coverage, telemetry.lane_linkage, insights.retry (recounted only to exclude retries), insights.failed, path.transition_novelty, telemetry.turn_linkage, telemetry.unknown_share |
| Reported, NO_THRESHOLD | 9 | workload_distribution_balance, workload_per_agent, workload_per_model, workload_concurrency_level, agent_utilization_rate, agent_idle_time, delegation_overhead_ratio, subagent_resource_overhead, parallel_execution_efficiency |
| NOT_CALCULATED | 16 | agent_overload_rate, agent_underutilization_rate, workload_scheduling_efficiency (R); task_execution_duration, delegation_efficiency (Q); task_resource_efficiency, task_cost_efficiency, task_duration_deviation, task_complexity_adjusted_cost, model_selection_efficiency, task_quality_preservation (M); workload_queue_wait_time (C); governance_constraint_compliance (D); workload_reallocation_potential, workload_optimization_gain (O); parallel_execution_speedup (S, not built) |

specs missing_metrics: cost_per_task and cache_efficiency are NOT_CALCULATED; redundant_reads is what WL-5 recounts.

## Inputs

- Runtime Monitoring (`specs.SPEC_CONSUMES`): evidence quality, the confidence scale; a verified INSUFFICIENT
  withholds EFFICIENT.
- Resource Management (`specs.SPEC_CONSUMES`): its verified RS-1 and RS-2 measures are WL-3's estate reading. They
  name the answer (ABOVE_ESTATE_ONLY or WITHIN_COMPARABLE) and are never counted.
- Case artifact task_classes_reference: the versioned task-class reference (contract task_classes, version 1,
  taxonomy, effective period, source, provider, approver, assignments; D-WL21, `cop_package.wl_task_class_reference`).
  A bare task_classes mapping (`{session_id: class}`, still read by Anomaly Detection) is not sufficient on its own;
  supplied beside the reference it must agree. `requirements.REQUIREMENTS` task_classes checks the reference.
- Case artifact agent_capacity (contract agent_capacity, version 1): validated when supplied, never compared
  (D-WL22, `cop_package.wl_capacity_reference`).
- Memory, through Context & Memory's retrieval contract: optimisation_outcome and usage_baseline, context only.

## Authority

Observe, record and recommend (NONE, WATCH). The package never proposes INSTRUCT. It never reassigns work, changes
an allocation, budget, quota, model or tool, and never intervenes (agents-harness row 18: "initiate only if
authorized").
