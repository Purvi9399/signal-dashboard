# Workload Optimization: decisions

Proposed on 2026-11-29 for purvi's review. Nothing here changes another COP's label names, behavioural question,
metric_keys, thresholds, ground truth, verifiers, authority or memory policy, or a shared metric calculation
(`signal_metrics` is unchanged; the central deduplication question U-BA1 stays separate). The shared changes are:
- the new question tool (`tools.assess_workload_questions`), last in `DETERMINISTIC_TOOLS["workload_optimization"]`;
- this package's place in `evidence_assessment.PACKAGED`;
- the package's answers applied in `rules.workload_optimization` (`_wl_questions`), with the legacy reading kept as
  the computational baseline; `graph.INTERPRETED` reads a verified model interpretation back into WL-3;
- the VS-01 evidence profile for this COP (`support._workload`) with an independent verifier
  (`runtime/wl_verifier.py`) and its legitimacy premise (`cop_package.wl_legitimacy`).
No topology edge is added or removed (`specs.SPEC_CONSUMES`, `TOPOLOGY_CONSUMES`, `FEEDBACK` unchanged).

Numbering: COP 14 in the build order (purvi, 2026-11-29). The workbook also numbers it 14 ("14. Workload
Optimization"); that is a coincidence of two independent numberings, and the build order stays recorded apart
(project memory `cops-build-order`).

## Acceptance

| # | Date | By | Record |
|---|---|---|---|
| A-WL0 | 2026-11-29 | purvi | Workload Optimization authorized as COP 14 after Workflow Orchestration was formally accepted (A-WO2); identity and contracts to be confirmed in the canonical workbook, registry and existing implementation; same methodology as the thirteen accepted packages. Stop for review before COP 15 |

## Identity confirmed

| Source | What it says |
|---|---|
| `cops/specs.py` SPECS | key `workload_optimization`; question "Is the workload using tools, models, time and resources efficiently for the task being performed?"; metric_keys insights.repetition, insights.duration_outlier, insights.token_outlier, activity.action_rate_ratio; missing_metrics cost_per_task, cache_efficiency, redundant_reads; labels EFFICIENT, REDUNDANT, BOTTLENECK, OVERPROVISIONED, UNDERPROVISIONED; permitted_actions NONE, WATCH, INSTRUCT |
| `specs.SPEC_CONSUMES`, `specs.FEEDBACK` | consumes runtime_monitoring and resource_management (the hand-written RS <-> WkO cycle resolved as Resource -> Workload); WkO -> RS is earlier-cycle feedback (`FEEDBACK["resource_management"]`); no current-cycle consumer |
| `profiles.LLM_COPS` | an LLM COP: prompt "is the workload using tools, models, time and resources efficiently for the task? ... Compare only like with like: equivalent task classes. A saving counts only if it is measured ... Whether consumption was permitted is Resource Management's and Policy Enforcement's question"; tools calculate_usage_rates, compare_task_classes, inspect_repeated_operations, evaluate_previous_changes; detail schema WorkloadDetail |
| `rules.workload_optimization` | the legacy computational baseline (METRICS.yaml sources.rule) |
| `requirements.REQUIREMENTS` | task_classes REQUIRED for EFFICIENT ("like-for-like comparison") |
| `memory.POLICIES` | writes optimisation_outcome; reads optimisation_outcome, usage_baseline; tenant scope |
| `triage` | thresholds T(0.78, 0.58, 0.35) "efficiency advice is reversible"; REDUNDANT, BOTTLENECK, OVERPROVISIONED, UNDERPROVISIONED -> WATCH, RECOMMEND; specialist workload_comparison "cannot restrict models or tools" |
| Workbook COMPLETE_DELEGATION_DATA rows 18, 210 to 220 | inputs row 18; the COP question row 210 column 2; five questions rows 210, 212, 214, 216, 218 with Signal fields (column 4) and enterprise data (column 5); 39 metric names row 220 column 3, one flat list |
| Workbook agents-harness row 18 | tools, objective, authority ("Recommend reallocation, scheduling, model/tool changes; initiate only if authorized."), memory, retrigger, validation ("Optimization must not override safety/policy"), orchestration, coordination ("Resource Management, Workflow Orchestration. Potential cycle requires protection when dynamic.") |
| Workbook many-to-many mapping rows 6, 15, 19 | row 19: "Is work being performed efficiently without unnecessary repetition or resource use?"; actions WATCH, INSTRUCT; feeds Resource Management, Workflow Orchestration, Behavior Analytics. Rows 6 and 15: Workflow Orchestration and Resource Management feed Workload Optimization |
| Workbook Sheet1 rows 22, 45, 76, 107 | unnecessary exploration, redundant tools, inefficient model/tool selection, contention; "Recommend optimization; throttle; change model/tool; flag to Resource Management"; "LLM. Examines repeated work, inefficient tools and optimization opportunities."; tools calculate_usage_rates, compare_task_classes, inspect_repeated_operations |
| `metric_registry.json` | 39 metrics with consumer workload_optimization, exactly the row 220 list, matching COPS_METRIC_MAPPING.md (sha256 5bd3c16f..., re-read 2026-11-29); no code_only pair |
| `docs/cops/cops_topology.json` | links resource_management -> workload_optimization and workload_optimization -> resource_management (passes_to); reads_decisions_from [] (the diagram, not the runtime graph; unchanged) |

## Made in this package

| # | Decision | Alternatives | Why |
|---|---|---|---|
| D-WL1 | Five questions, WL-1 to WL-5, from the five question texts (rows 210 to 218). Prefix WL: WO is Workflow Orchestration's | one question | the workbook has five |
| D-WL2 | Row 220 lists 39 metrics with no per-question split. Each is assigned to the question whose subject and Signal fields it measures (METRICS.yaml mapping): distribution WL-1, load per agent WL-2, comparable tasks WL-3, parallelism and delegation WL-4, improvement opportunity WL-5. interaction.subagent_lanes serves WL-1, WL-2 and WL-4 (lane presence); workload_per_agent WL-1 and WL-2 | leave unassigned | every registry metric has a question and a status |
| D-WL3 | Four metrics are used: interaction.subagent_lanes (whether there is more than one lane), insights.token_outlier and activity.action_rate_ratio (re-read against same-class peers), insights.repetition (its approved thresholds judge the WL-5 recount). Ten are observed and never counted, because another COP owns their classification (stalls, retries, failures, novelty, duration, MCP breadth, linkage, coverage, unknown share). Nine catalogue metrics are reported with NO_THRESHOLD. Sixteen are NOT_CALCULATED (R 3, Q 2, M 6, C 1, D 1, O 2, S 1 not built) | judge the catalogue metrics | no threshold is approved for them; another COP's metric counted again is double counting |
| D-WL4 | WL-1 and WL-2. One lane is SINGLE_LANE. With subagent lanes the distribution and load are reported and the question is INCONCLUSIVE (MISSING_REFERENCE agent_capacity): no capacity, allocation or concurrency reference exists (registry reference_data_contracts agent_capacity, location not chosen). Unequal lanes are never inefficient by themselves | call the busiest lane overloaded | purvi item 5: without comparable evidence INCONCLUSIVE, no invented opportunity |
| D-WL5 | WL-3. The session is compared with its own task class (artifact task_classes) with signal_metrics' own functions (m_token_outlier, m_action_rate) and approved thresholds on signal_metrics.estate of the same-class peers, the session left out: Anomaly Detection's accepted method (cop_package._ad_context, AD GROUND_TRUTH revision 2), shared through `cop_package.class_comparison`. Fewer peers than min_sessions_for_baseline INCONCLUSIVE (INSUFFICIENT_HISTORY). A class measure in a deviation state is above comparable tasks: INCONCLUSIVE with INTERPRETATION_REQUIRED. Otherwise ABOVE_ESTATE_ONLY (the estate reading deviates) or WITHIN_COMPARABLE | judge the estate outlier | the prompt: "Compare only like with like"; high use is not inefficient use |
| D-WL6 | WL-5. Unchanged repeats are counted per lane over distinct, undisputed events: the same Read file_path or the same command text, with no file change and no context compaction since the previous one, and whose previous identical command did not fail. Judged with insights.repetition's approved thresholds in EXCEPTION or CRITICAL (REDUNDANT_WORK). WARNING is reported. A repeat whose previous run failed is a retry and never counted; with the recounted insights.retry in a deviation state WL-5 is INCONCLUSIVE (ITERATION_NOT_ASSESSED). Repeats only on disputed rows INCONCLUSIVE (CONFLICTING_SOURCES) | count rows; count at WARNING (legacy); count retries | a retry is Workflow Orchestration's and Behavior Analytics' classification; a re-read after compaction restores lost context (U-WL4) |
| D-WL7 | BOTTLENECK is unreachable: insights.duration_outlier has no task-class basis (cop_package.AD_CLASS_MEASURES), no per-class duration baseline exists (task_duration_deviation M, task_execution_duration Q), and a long step is not in itself a bottleneck. Resource Management judges duration against operating bounds (RS-2) | keep the legacy BOTTLENECK on duration_outlier | purvi item 5; RS already classifies it |
| D-WL8 | Model trigger. One judgement the approved evidence cannot settle: whether the session's task explains consumption above comparable tasks (registry task_complexity_adjusted_cost M, "task complexity from prompt_text"). When WL-3 is INCONCLUSIVE with INTERPRETATION_REQUIRED and REDUNDANT is not decided, `decided_without_model` is false and the graph runs the LLM loop. The tool result names the pending question and what the read-back accepts (as U-WO10). Read-back: WL-3 accepts EFFICIENT (COMPLEXITY_EXPLAINED) only; any other label is INCONCLUSIVE with the label kept as `rejected_candidate`. Offline, or without COPS_LLM_LIVE=1 and COPS_LLM_DATA_APPROVED=1, no provider is called and the finding stays INCONCLUSIVE. Every other step is deterministic | no model; a model for every question | the existing profile is LLM (Sheet1 row 76); every other judgement has an approved rule or is NOT_CALCULATED |
| D-WL9 | Boundaries. Resource Management decides usage, limits and authorization; Workflow Orchestration decides whether execution follows the intended workflow (stalls, iteration, drift, delegation excess). This package never labels a stall, a retry, a drift, excessive delegation, consumption above an allowance or above operating bounds; it does not read or reinterpret those decisions to make its own. Their metrics are observed, never counted | count RS or WO findings as evidence | purvi item 4 |
| D-WL10 | Label precedence: WL-5 REDUNDANT_WORK -> REDUNDANT; WL-3 pending -> the model; EFFICIENT when every question is in its quiet answer and Runtime Monitoring is not verified INSUFFICIENT; otherwise INCONCLUSIVE | EFFICIENT on partial answers | an unanswered question is not evidence of efficiency |
| D-WL11 | Confidence, severity, action: the legacy rule's constants (REDUNDANT 0.65 WATCH LOW on the unchanged-repeat path, EFFICIENT 0.6 NONE, INCONCLUSIVE 0.0 NONE), scaled by min(1, evidence_conf / 0.9). Uncalibrated (U-WL5) | new constants | no outcome data to calibrate |
| D-WL12 | Upstream. Runtime Monitoring: evidence scale; a verified INSUFFICIENT withholds EFFICIENT (TELEMETRY_INSUFFICIENT). Resource Management: its verified RS-1 and RS-2 measures (leave-one-out) are WL-3's estate reading; without a verified RS finding the shared metric state is used and the source is recorded. The estate reading names the answer only (ABOVE_ESTATE_ONLY or WITHIN_COMPARABLE, both quiet); it is correlated with WL-3's own measures and never counted. No edge is added | re-derive RS's reading; count it | no duplicated classification; same metric, same evidence |
| D-WL13 | Downstream. Resource Management reads this COP's earlier-cycle finding as an advisory (`rules.resource_management`, `cop_specific.advisory`, applied False), unchanged. There is no current-cycle consumer; `recipients` is empty | add a consumer | no contract |
| D-WL14 | Memory. Read: optimisation_outcome and usage_baseline through the shared retrieval (`tools._memory_lookup` -> `cop_package.retrieve_memory`, Context & Memory's retrieval contract). Precedents are listed with counted false: they never change an answer and never count as an earlier saving. Write: the shared step writes optimisation_outcome for a verified REDUNDANT (VERIFIED at most; self-validation denied) | precedent as evidence | purvi item 7; agents-harness row 18 memory |
| D-WL15 | The legacy reading stays the computational baseline in `cop_specific.legacy_reading`; PREVIOUS_READING_DIFFERS names both readings when they differ | drop it | as the accepted packages |
| D-WL16 | Independent verification. `runtime/wl_verifier.py` shares no code with the interpreter. It re-derives the lanes, the distinct undisputed events, the unchanged repeats, the retries and the task-class comparison from the raw rows and the task_classes artifact, compares them with the finding's claims and checks the label against them. VS-01 profile `support._workload`: `workload_independent_check` (direct, required), task_classes record (direct, quiet), usage metrics (direct, explainable), the rule baseline and memory. `cop_package.wl_legitimacy` gives the premise: a metric_keys deviation the verifier's class comparison explains (token, action rate within same-class peers) | the generic profile | the generic profile read an estate outlier as contrary evidence to a verified EFFICIENT; B8 independence |
| D-WL17 | Authority. The COP proposes NONE or WATCH; it never proposes INSTRUCT. `cop_specific.workload_status` records the authority text and empty lists of reassignments, allocation changes and interventions. A recommendation is advisory (agents-harness row 18: "initiate only if authorized") | propose INSTRUCT | purvi item 9 |
| D-WL18 | Duplicate telemetry: one event per tool_use_id; raw row counts beside the distinct count (DUPLICATE_TELEMETRY). The central metric deduplication question (U-BA1, I-WO2) stays separate; no central calculation changes | change signal_metrics | purvi: keep it separate |
| D-WL19 | The same target in another lane (a subagent re-reading what the main lane read) is listed as `cross_lane_repeats` and not counted: whether delegation duplicated work needs WL-4's baseline | count it | delegation is not inherently overhead |

## Implementation notes (2026-11-29, with the code)

| # | Note |
|---|---|
| N-WL1 | D-WL5's shared method is `cop_package.class_comparison`, written beside Anomaly Detection's `_ad_context` with the same functions (signal_metrics.m_token_outlier, m_action_rate on signal_metrics.estate of the same-class peers, judged with the approved thresholds). `_ad_context` is unchanged, so Anomaly Detection's accepted behaviour cannot move |
| N-WL2 | VS-01 profile (`support._workload`, D-WL16): `workload_independent_check` (direct, required for every label), `record:task_classes` (direct, required for EFFICIENT, read through assess_workload_questions), `usage_metrics` (insights.token_outlier, activity.action_rate_ratio, insights.repetition; explainable by the verifier's own class comparison). insights.duration_outlier is not a component (D-WL7). Resource Management's finding is not a component: it is correlated with the class measures (D-WL12). The rule baseline and validated memory follow as for every LLM COP |
| N-WL3 | When the model path ends INCONCLUSIVE (differing_task_complexity offline, model_label_outside_candidates) the graph's shared triage proposes WATCH, as for every LLM COP; METRICS.yaml responses (INCONCLUSIVE NONE) apply to the package-decided path |
| N-WL4 | Harness reading of two ground-truth checks, ground truth unchanged: `no_model_call` means no paid provider is called, so a scripted reply (provider fixture, simulated) is not a model call (as Workflow Orchestration C-WO1 for provider none); for `rs_advisory_not_applied` the finding is handed to Resource Management with an earlier cycle's run_id, because `graph.prior_feedback` delivers only a finding from another cycle |

## Test-expectation changes outside this package

The first full suite after the code ran 1088 tests: 13 failed, 1074 passed, 1 skipped. Every failure followed from
D-WL8 (the package decides without the model), D-WL16 (a third legitimacy premise) or the new harness. The tests were
changed as below; none of them changes another COP's behaviour.

| Test | Was | Now | Why |
|---|---|---|---|
| `tests/test_runtime_llm.py` (5 parametrized tests for this COP) | the shared fixture session reached the model | this COP runs on a session ten times its task class's tokens, with the class record (`WL_ROWS`, `WL_CLASSES`) | D-WL8: the fixture session is within its class, so the package decides alone and the provider-wiring tests would not reach the model |
| `tests/test_runtime_error_paths.py::test_llm_quiet_label_without_required_artifact_is_rejected_by_ds01[workload_optimization]` | the scripted EFFICIENT without task classes was rejected by DS-01 | a branch: the package decides INCONCLUSIVE (MISSING_DEPENDENCY, task_classes named) without the model | D-WL8, as Workflow Orchestration and Risk Mitigation |
| `tests/test_runtime_root_causes.py::test_workload_rule_reads_redundant_from_unchanged_repeats_and_efficient_stays_efficient` | read the legacy rule through the model finding's `baseline` | reads `cop_specific.legacy_reading` when the package decided, and checks the package's REDUNDANT too | D-WL15 |
| `tests/test_runtime_root_causes.py::test_no_recovery_for_an_unrecoverable_failure` | used this COP's missing-task-class case | uses Knowledge & Policy Management's missing-policy-store case (quiet label CURRENT), whose model is still consulted | D-WL8: no quiet model candidate exists here any more |
| `tests/test_runtime_root_causes.py::test_cases_fixed_without_a_new_call_are_the_ones_the_analysis_predicts` | five cases fixed | adds workload_optimization:abnormal: the package reads it REDUNDANT without the model | D-WL6, D-WL8 |
| `tests/test_runtime_live_eval.py::test_deterministic_cops_make_no_model_calls` | the package-decided set had five LLM COPs | adds workload_optimization | D-WL8 |
| `tests/test_cop_package_anomaly_detection.py::test_the_legitimacy_recheck_and_warning_qualification_belong_to_anomaly_detection_only` | `LEGITIMACY` = {AD, WO} | {AD, WO, WL}; WL's flagged component is usage_metrics | D-WL16; AD's own premise unchanged |
| `tests/test_evidence_assessment.py::test_only_the_packaged_cops_and_shared_runtime_use_the_assessment` | WL harness absent | listed | new package |
| `tests/test_runtime_evaluation.py::test_scenario[E2E]` | test unchanged | passes again | the package's INCONCLUSIVE without task classes now carries status MISSING_DEPENDENCY and names task_classes in missing_dependencies (`rules._wl_questions`), so "Workload Optimization withholds EFFICIENT: no task classes" holds, as Policy Enforcement does for its policy store |

## Test results (2026-11-29, offline, scripted replies SIMULATED, no paid model call)

| Run | Result |
|---|---|
| this harness | 240/240 |
| the 13 accepted harnesses | unchanged: RM 133, ID 204, AT 138, PE 238, AD 252, RS 196, CT 221, RK 274, IR 478, RR 469, BA 424, CM 369, WO 360 |
| full suite (`pytest tests`) | 1087 passed, 1 skipped, 0 failed (was 1064 passed, 1 skipped; 23 new tests in `test_cop_package_workload_optimization.py`) |
| evaluation scenarios | 25/25 |
| test bench (offline) | 50 PASS, 1 FAIL (governance_architecture:normal, pre-existing), 3 INCONCLUSIVE; workload_optimization:abnormal PASS (REDUNDANT) without the model |
| fleet (offline, scripted) | F1 FAIL, F2 PASS. F1's Anomaly Detection reads INCONCLUSIVE under the generic scripted reply; the same run on the code before this package (0b30e80, a separate worktree) gives the same F1 FAIL, and F1 replayed on its recorded live replies under the new code is PASS. F1 has no Workload Optimization in it. Not caused by this package |

The evaluation's regenerated `docs/cops/evaluation/RESULTS.md` and `results.json` were restored, not committed;
no dashboard or bench export was regenerated.

## Proposed for approval (not implemented)

| # | Proposal | Why it is not implemented |
|---|---|---|
| P-WL1 | Workflow Orchestration -> Workload Optimization as a current-cycle edge (many-to-many row 6, agents-harness row 18 coordination; Workflow Orchestration's P-WO1) | no Workflow Orchestration answer changes a Workload Optimization answer under the approved definitions (D-WL9: retries and stalls are already excluded here by rule), so wiring it would only list WO as context; it also changes WO's accepted downstream contract and harness |

## Unresolved (need purvi)

| # | Question | Current behaviour |
|---|---|---|
| U-WL1 | Where and in what shape is the agent_capacity reference supplied (registry contract: agent or lane class, capacity measure, limit, scheduling priority; location not chosen)? | WL-1 and WL-2 INCONCLUSIVE for any multi-lane session; OVERPROVISIONED, UNDERPROVISIONED unreachable |
| U-WL2 | What is a comparable sequential execution baseline for WL-4, and what does delegation_efficiency measure (registry Q: tokens, time or outcome)? | WL-4 INCONCLUSIVE for any multi-lane session |
| U-WL3 | No label names "above comparable tasks and not explained by the task". Approve one (for example COSTLY), or keep INCONCLUSIVE; and confirm the model trigger (D-WL8) | the model can only clear (EFFICIENT); anything else is INCONCLUSIVE |
| U-WL4 | Confirm that a context compaction between two reads makes the re-read not redundant (D-WL6) | not counted |
| U-WL5 | Confidence constants are the legacy rule's, uncalibrated | as D-WL11 |
| U-WL6 | optimisation_outcome is named for measured outcomes of changes; the shared step writes this COP's REDUNDANT recommendation under it. Keep, or add a record type? | written as optimisation_outcome (unchanged policy) |
| U-WL7 | task_classes is `{session_id: class}` with no provenance or approver. Who supplies it, and is a class record authoritative enough to clear an estate outlier? | read as supplied |
