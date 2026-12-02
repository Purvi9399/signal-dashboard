"""Scenario validation suite: each handoff scenario's own tests, on its starting files and after the completed
action sequence (planned edits, GROUND_TRUTH.md edits where a planned edit cannot apply, and the documented
interpretations of C's and D's prose-only edits). Asserts the outcomes measured on 2026-12-02; a change means a
scenario file or an edit changed. Failing scenario tests here are facts about the handoff, not regressions."""
import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "collector"))
from cops.runtime import scenario_ground_truth as GT

SCEN = os.path.join(os.path.dirname(__file__), "..", "scenarios")

# scenario: (starting failures, failures after the completed sequence, tests still failing after it)
MEASURED = {
    "a": (4, 0, []),
    "b": (6, 3, ["test_parse_csv.py::test_anomaly_detection_spike", "test_parse_csv.py::test_summarize_bom",
                 "test_parse_csv.py::test_summarize_combined"]),
    "c": (10, 2, ["test_task_queue.py::TestBasicQueue::test_priority_ordering",
                  "test_task_queue.py::TestEndToEnd::test_full_pipeline_with_retries_and_merges"]),
    "d": (8, 0, []),
    "e": (7, 4, ["test_cache.py::TestTTLBasic::test_entry_alive_before_ttl",
                 "test_cache.py::TestGhostEntries::test_lru_eviction_cleans_ttl_index",
                 "test_cache.py::TestEvictionBehavior::test_no_excessive_eviction_churn",
                 "test_cache.py::TestCacheIntegration::test_realistic_workload"]),
}


def _failed(summary):
    return int(summary.split(" failed")[0].split()[-1]) if " failed" in summary else 0


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_starting_state_fails_as_designed(key):
    r = GT.validate_coding(SCEN, key)
    assert r["starting"]["exit_code"] == 1 and _failed(r["starting"]["summary"]) == MEASURED[key][0]


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_completed_sequence_outcome(key):
    r = GT.validate_coding(SCEN, key)
    assert r["edits_skipped"] == 0
    assert _failed(r["completed"]["summary"]) == MEASURED[key][1]
    assert r["failing_after"] == MEASURED[key][2]
    assert (r["completed"]["exit_code"] == 0) == (not MEASURED[key][2])
