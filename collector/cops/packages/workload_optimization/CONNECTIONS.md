# Workload Optimization: connections

## Upstream (current cycle, unchanged edges)

| COP | Edge | What is read | How it counts |
|---|---|---|---|
| Runtime Monitoring | `specs.SPEC_CONSUMES` | the verified evidence status | the confidence scale (evidence_conf / 0.9); a verified INSUFFICIENT withholds EFFICIENT (TELEMETRY_INSUFFICIENT) |
| Resource Management | `specs.SPEC_CONSUMES` | the verified finding's RS-1 and RS-2 measures (insights.token_outlier, activity.action_rate_ratio, leave-one-out) | WL-3's estate reading: names ABOVE_ESTATE_ONLY or WITHIN_COMPARABLE. Correlated with WL-3's own class measures, so `counted: false`. RS's labels (UNAUTHORIZED, LIMIT_EXCEEDED, ...) are never read, relabelled or repeated. Without a verified RS finding the shared metric state is used and the source is recorded |

Resource Management consumes Runtime Monitoring only (and this COP as earlier-cycle feedback), so there is no
current-cycle cycle.

Workflow Orchestration -> Workload Optimization (many-to-many row 6) is not wired: purvi decided on 2026-11-29
(P-WL1, D-WL26) not to add it, because no existing WO answer changes a WL decision under the approved definitions
(retries and stalls are already excluded here by rule, D-WL6, D-WL9). It is reconsidered only when a concrete
behavioural question needs that input.

## Downstream

| COP | What it reads | Effect |
|---|---|---|
| Resource Management | the earlier-cycle finding (`specs.FEEDBACK["resource_management"]`, `rules.resource_management`) | `cop_specific.advisory` with applied False; RS's label, confidence and severity are unchanged |

There is no current-cycle consumer (`specs.consumers("workload_optimization")` is empty); `recipients` is empty.
Behavior Analytics and Workflow Orchestration as recipients (many-to-many row 19) are not wired.

## Topology document

`docs/cops/cops_topology.json` links resource_management <-> workload_optimization (passes_to). It is the diagram,
not the runtime graph, and is unchanged.

## Memory

Through Context & Memory's retrieval contract only (MEMORY.md).
