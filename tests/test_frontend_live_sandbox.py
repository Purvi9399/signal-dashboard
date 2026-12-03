"""Regression: the staging dashboard (built without Supabase settings, served by the cloud-mode API) must open Live
sandbox. Before the fix, App fetched "undefined/rest/v1/observables", the API's SPA fallback answered with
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


def test_live_sandbox_renders_without_the_legacy_data_source(site):
    assert "failed" not in site, site
    assert site["page_errors"] == []
    assert len(site["scenarios"]) == 5 and site["enterprise"] and site["run_enabled"]
    assert site["live_sandbox_after_navigation"]


def test_unconfigured_legacy_source_is_reported_not_fetched(site):
    assert site["legacy_requests"] == []
    assert "not configured" in site["legacy_status"] and "Unexpected token" not in site["legacy_status"]
