"""Regression: the staging app (built without Supabase settings, served by the cloud-mode API) must render every
section and open the Sandbox. Before the fix, App fetched "undefined/rest/v1/observables", the API's SPA fallback answered with
index.html and the sidebar showed "Unexpected token '<'"; and LiveSandbox read history.sessions.length from the cloud
/api/enterprise answer ({history_version, stored}), threw, and unmounted the whole app.

Needs node, the repo's node_modules and Playwright with its Chromium; skipped otherwise."""
import json, os, shutil, subprocess, sys
import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_cloud_mode import _start  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
SMOKE = os.path.join(os.path.dirname(__file__), "frontend", "live_sandbox_smoke.cjs")


def _have_tools():
    if not shutil.which("node") or not os.path.isdir(os.path.join(ROOT, "node_modules", "vite")):
        return False
    return subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(not _have_tools(), reason="node, node_modules or playwright not available")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp("fe")
    env = {k: v for k, v in os.environ.items() if not k.startswith("VITE_")}   # as in the staging image
    subprocess.run(["npx", "vite", "build", "--outDir", str(root / "dist"), "--emptyOutDir"], cwd=ROOT, env=env,
                   check=True, capture_output=True, timeout=300)
    p, base = _start(root / "store", root / "cache", root / "dist")
    try:
        r = subprocess.run(["node", SMOKE, base + "/"], capture_output=True, text=True, timeout=120)
        yield json.loads(r.stdout.strip().splitlines()[-1])
    finally:
        p.terminate()
        p.wait()


def test_every_section_renders_without_the_estate_data_source(site):
    assert "failed" not in site, site
    assert site["page_errors"] == []
    assert {k: v["heading"] for k, v in site["sections"].items()} == {
        "Overview": "Overview", "Agents & Sessions": "Agents & Sessions", "Execution Explorer": "Execution Explorer",
        "Governance": "Governance", "Investigations": "Investigations", "Sandbox": "Sandbox"}


def test_sandbox_offers_the_five_tasks_and_can_run(site):
    assert len(site["tasks"]) == 5 and site["run_enabled"] and site["sandbox_after_navigation"]
    assert not any("scenario_" in t for t in site["tasks"])


def test_unconfigured_estate_source_is_reported_not_fetched(site):
    assert site["legacy_requests"] == []
    assert "not configured" in site["sources"] and "Unexpected token" not in site["sources"]


def test_no_internal_development_terms_on_screen(site):
    assert site["forbidden"] == []
