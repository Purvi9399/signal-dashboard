# Workload Optimization: interpretation

Observation (`observe_workload_optimization`) answers the five questions from the metrics, the rows, the task
classes and the consumed findings. Interpretation (`decide_workload_optimization`, `wl_label`) turns the answers
into the label. The model, when consulted, answers WL-3 only; its answer is read back into WL-3 and the label is
recomputed (`interpreted_workload_optimization`).

## Observation

Events: one row per tool_use_id (else observable_id), in time order (`_ba_events`); disputed rows
(collectors_agree false) are left out and listed.

| Question | Answer when |
|---|---|
| WL-1 | one agent lane SINGLE_LANE; with subagent lanes the distribution is reported and the answer is INCONCLUSIVE: MISSING_REFERENCE agent_capacity (none supplied), UNTRUSTED_REFERENCE (the reference fails its contract) or CLASSIFICATION_NOT_APPROVED (valid, but no allocation rule is approved; nothing is compared) |
| WL-2 | one agent lane SINGLE_LANE; otherwise the load per lane is reported and the answer is INCONCLUSIVE, as WL-1 (overload and underutilization are never classified). A stall is observed, never relabelled |
| WL-3 | a blocking check (CONFLICTING_SOURCES) INCONCLUSIVE; a task-class record without trustworthy provenance (a bare mapping, or a reference not approved, incomplete, of another version, not covering the session, or giving the session a class outside its taxonomy) INCONCLUSIVE (UNTRUSTED_REFERENCE task_classes); a bare mapping that disagrees with the reference INCONCLUSIVE (CONFLICTING_SOURCES); no task class for the session INCONCLUSIVE (MISSING_REFERENCE task_classes); a class measure that cannot be measured INCONCLUSIVE (MISSING_DATA); fewer same-class peers than min_sessions_for_baseline INCONCLUSIVE (INSUFFICIENT_HISTORY); a class measure in EXCEPTION or CRITICAL INCONCLUSIVE with INTERPRETATION_REQUIRED; otherwise ABOVE_ESTATE_ONLY when the estate reading deviates, else WITHIN_COMPARABLE |
| WL-4 | no subagent lane NO_DELEGATION; otherwise INCONCLUSIVE (MISSING_REFERENCE sequential_baseline) with the delegation metrics reported |
| WL-5 | unchanged repeats per lane in EXCEPTION or CRITICAL on insights.repetition's thresholds REDUNDANT_WORK; repeats only when disputed rows are included INCONCLUSIVE (CONFLICTING_SOURCES); recounted insights.retry in a deviation state INCONCLUSIVE (ITERATION_NOT_ASSESSED); otherwise NO_OPPORTUNITY_SHOWN |

An unchanged repeat: the same Read file_path, or the same command text, in the same lane, with no file change and
no context compaction since the previous one, and whose previous identical command did not fail. Cross-lane repeats
are listed, not counted. High consumption, a long step, many calls, many lanes and delegation are never by
themselves inefficient.

## Label

In order:

1. WL-5 REDUNDANT_WORK: REDUNDANT (LOW, 0.65, WATCH).
2. WL-3 waiting for interpretation: the model is consulted. Without a verified interpretation: INCONCLUSIVE.
3. EFFICIENT (NONE, 0.6, NONE) when WL-1 and WL-2 are SINGLE_LANE, WL-3 is WITHIN_COMPARABLE, ABOVE_ESTATE_ONLY or
   COMPLEXITY_EXPLAINED, WL-4 is NO_DELEGATION, WL-5 is NO_OPPORTUNITY_SHOWN, and Runtime Monitoring is not
   verified INSUFFICIENT.
4. Otherwise INCONCLUSIVE (0.0, NONE).

BOTTLENECK, OVERPROVISIONED and UNDERPROVISIONED are unreachable (METRICS.yaml unreachable). Confidence is scaled by
min(1, evidence_conf / 0.9).

## The model (D-WL8)

Trigger: WL-3 is INCONCLUSIVE with INTERPRETATION_REQUIRED (above comparable tasks) and WL-5 did not decide
REDUNDANT. Then `cop_specific.decided_without_model` is false and the graph runs the LLM loop; otherwise the stop
reason is `decided_by_package_without_model`. The tool result names the pending question and what the read-back
accepts. Offline, or without COPS_LLM_LIVE=1 and COPS_LLM_DATA_APPROVED=1, no provider is called and the finding
stays INCONCLUSIVE.

Read-back: WL-3 accepts EFFICIENT (COMPLEXITY_EXPLAINED) only, and only when the reply cites attributable task
evidence (purvi, 2026-11-29, U-WL3; D-WL20): `detail.task_evidence` lists at least one reference, and every reference
is one of WL-3's `basis.task_evidence`, the session's undisputed prompts carrying prompt_text
(`cop_package.wl_task_evidence`, listed to the model by assess_workload_questions, prompt_text cut to 400
characters). A plausible explanation alone never establishes EFFICIENT: without valid citations WL-3 stays
INCONCLUSIVE (UNSUPPORTED_EXPLANATION, `wl_cited_task_evidence`) with EFFICIENT kept as `rejected_candidate`. Any
other label makes the finding INCONCLUSIVE with the label kept as `rejected_candidate`. No new label (COSTLY) exists:
unexplained consumption above comparable tasks is INCONCLUSIVE.

## Verification

The independent verifier (`runtime/wl_verifier.py`) shares no code with this interpreter. It re-derives the lanes,
the distinct undisputed events, the unchanged repeats, the retries and the task-class peers from the raw rows and the
task_classes_reference artifact, which it validates against the contract itself (`task_class_provenance`). For a
model's EFFICIENT above comparable tasks it resolves every cited task_evidence reference against the session's own
rows (`complexity_evidence`): a reference that is not a row of this session, not a prompt, a prompt with no text or a
disputed row fails, as does no citation. It compares them with the finding's claims and checks the label against them. VS-01 grades
the finding on that check (`workload_independent_check`, required) with the task class record, the usage metrics,
the rule baseline and memory (`support._workload`). A failed check opposes the reading.
