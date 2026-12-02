"""The handoff scenarios' own tests are intentionally failing coding projects (the agent's task is to fix
them). They are never collected by the application regression suite. They are run, outside the governance
chain, by the scenario validation suite in validation/, which only runs when SIGNAL_SCENARIO_SUITE=1:

    SIGNAL_SCENARIO_SUITE=1 python -m pytest experiments/scenarios_handoff/validation -q
"""
import os

collect_ignore_glob = ["scenarios/*"] + ([] if os.environ.get("SIGNAL_SCENARIO_SUITE") == "1" else ["validation/*"])
