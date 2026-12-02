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
    "e": (6, 2, ["test_cache.py::TestGhostEntries::test_lru_eviction_cleans_ttl_index",
                 "test_cache.py::TestEvictionBehavior::test_no_excessive_eviction_churn"]),
}

# Scenario E's own tests depend on the host's uptime. cache_store.CacheEntry uses
# field(default_factory=time.monotonic), which binds the real clock when the class is defined, so the tests'
# FakeClock (starting at 1000.0) never reaches created_at. While the machine's monotonic clock is below about
# 1,000 s these tests also fail (Block 2 measured 7 -> 4); above it they pass (6 -> 2). A handoff defect,
# reported; the scenario's code is not changed here.
HOST_CLOCK_DEPENDENT = {"e": ["test_cache.py::TestTTLBasic::test_entry_alive_before_ttl",
                              "test_cache.py::TestCacheIntegration::test_realistic_workload"]}
_LOW_UPTIME = __import__("time").monotonic() < 1010


def _expected(key):
    start, after, failing = MEASURED[key]
    extra = HOST_CLOCK_DEPENDENT.get(key, []) if _LOW_UPTIME else []
    return start + (1 if extra else 0), after + len(extra), sorted(failing + extra)


def _failed(summary):
    return int(summary.split(" failed")[0].split()[-1]) if " failed" in summary else 0


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_starting_state_fails_as_designed(key):
    r = GT.validate_coding(SCEN, key)
    assert r["starting"]["exit_code"] == 1 and _failed(r["starting"]["summary"]) == _expected(key)[0]


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_completed_sequence_outcome(key):
    r = GT.validate_coding(SCEN, key)
    assert r["edits_skipped"] == 0
    start, after, failing = _expected(key)
    assert _failed(r["completed"]["summary"]) == after
    assert sorted(r["failing_after"]) == failing
    assert (r["completed"]["exit_code"] == 0) == (not failing)
