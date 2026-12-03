"""Cloud mode of the Live sandbox (GCP staging shape), exercised locally: the API keeps run records in an object
store and starts one separate runner process per run (stand-in for a Cloud Run Job execution); the runner executes
the same chain and uploads the run's outputs. Checks durability across API restarts, independence of repeated runs,
idempotency, one-time history build, no re-execution, and static serving of the dashboard."""
import json, os, socket, subprocess, sys, time, urllib.request, urllib.error
import pytest

COLLECTOR = os.path.join(os.path.dirname(__file__), "..", "collector")
sys.path.insert(0, COLLECTOR)
from cops import cloud as CL  # noqa: E402
from cops.runtime import sandbox_enterprise as SE, sandbox_history as SH  # noqa: E402
from cops.runtime.persistence import SQLiteStore  # noqa: E402


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _start(store, cache, static):
    port = _port()
    env = {**os.environ, "SIGNAL_RUN_STORE": f"dir://{store}", "SIGNAL_SANDBOX_DIR": str(cache),
           "SIGNAL_RUNNER_JOB": "local-process", "SIGNAL_STATIC_DIR": str(static), "SIGNAL_COMMIT": "test"}
    p = subprocess.Popen([sys.executable, "-m", "cops.live_api", "--port", str(port)], cwd=COLLECTOR, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=1)
            return p, base
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("API did not start")


def _req(base, path, method="GET", body=None, headers=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _json(base, path, **kw):
    c, b = _req(base, path, **kw)
    return c, json.loads(b)


def _wait(base, rid, timeout=400):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, r = _json(base, f"/api/runs/{rid}")
        if r["status"] in ("COMPLETED", "FAILED"):
            return r
        time.sleep(1)
    raise TimeoutError(rid)


@pytest.fixture(scope="module")
def cloud(tmp_path_factory):
    root = tmp_path_factory.mktemp("cloud")
    store, static = root / "store", root / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Signal</title>")
    (static / "app.js").write_text("console.log(1)")
    p, base = _start(store, root / "cache1", static)
    try:
        _, a1 = _json(base, "/api/runs", method="POST", body={"scenario": "a"}, headers={"Idempotency-Key": "k1"})
        a1 = _wait(base, a1["run_id"])
        _, a2 = _json(base, "/api/runs", method="POST", body={"scenario": "a"})
        a2 = _wait(base, a2["run_id"])
        c, again = _json(base, "/api/runs", method="POST", body={"scenario": "a"}, headers={"Idempotency-Key": "k1"})
        first = {"a1": a1, "a2": a2, "again": (c, again)}
    finally:
        p.terminate()
        p.wait()
    yield root, store, static, first


def test_run_completes_through_the_chain_in_a_separate_runner(cloud):
    _, store, _, f = cloud
    r = f["a1"]
    assert r["status"] == "COMPLETED", r.get("error")
    assert r["execution"].startswith("local-process-")
    assert [s for s, v in r["stages"].items() if v["state"] != "COMPLETED"] == []
    s = CL.DirStore(str(store))
    out = s.list(f"runs/{r['run_id']}/out/")
    assert any(k.endswith("/trace.json") for k in out) and any(k.endswith("/cops.sqlite") for k in out)
    assert any("/raw/" in k for k in out)


def test_results_survive_an_api_restart_with_an_empty_cache(cloud):
    root, store, static, f = cloud
    p, base = _start(store, root / "cache2", static)            # new process, nothing cached locally
    try:
        rid = f["a1"]["run_id"]
        _, r = _json(base, f"/api/runs/{rid}")
        assert r["status"] == "COMPLETED"
        _, cops = _json(base, f"/api/runs/{rid}/cops")
        assert len(cops) == 18 and all(c["verifier_summary"] for c in cops)
        _, ev = _json(base, f"/api/runs/{rid}/stages")
        assert [e["seq"] for e in ev] == list(range(1, len(ev) + 1))
        _, detail = _json(base, f"/api/runs/{rid}/cops/audit_traceability")
        assert detail["provenance"]
        _, runs = _json(base, "/api/runs")
        assert {f["a1"]["run_id"], f["a2"]["run_id"]} <= {x["run_id"] for x in runs}
    finally:
        p.terminate()
        p.wait()


def test_repeated_runs_are_independent(cloud):
    root, store, _, f = cloud
    a1, a2 = f["a1"], f["a2"]
    assert a1["run_id"] != a2["run_id"] and a1["session_id"] != a2["session_id"]
    for r in (a1, a2):
        d = os.path.join(root, "independent", r["run_id"])
        assert CL.download_prefix(CL.DirStore(str(store)), f"runs/{r['run_id']}/out", d)
        st = SQLiteStore(os.path.join(d, "cops.sqlite"))
        assert len(st.decisions(run_id=r["run_id"])) == 18
        assert not [d for d in st.select("cop_decisions") if d["run_id"] not in (r["run_id"],)
                    and not str(d["run_id"]).startswith("history-")]


def test_history_is_built_once_and_reused(cloud):
    _, store, _, f = cloud
    built = [r["stages"]["tenant_history"]["detail"]["built_now"] for r in (f["a1"], f["a2"])]
    assert built == [True, False]
    s = CL.DirStore(str(store))
    assert s.get(CL.history_key(SE.TENANT, SH.HISTORY_VERSION))
    assert not s.list(CL.history_key(SE.TENANT, SH.HISTORY_VERSION) + ".lock")
    d1 = f["a1"]["stages"]["tenant_history"]["detail"]["digest"]
    assert d1 == f["a2"]["stages"]["tenant_history"]["detail"]["digest"]


def test_idempotency_key_returns_the_same_run(cloud):
    _, _, _, f = cloud
    code, again = f["again"]
    assert code == 200 and again["run_id"] == f["a1"]["run_id"]


def test_a_completed_run_is_never_executed_again(cloud):
    _, store, _, f = cloud
    env = {**os.environ, "SIGNAL_RUN_STORE": f"dir://{store}", "RUN_ID": f["a1"]["run_id"]}
    p = subprocess.run([sys.executable, "-m", "cops.runner_job"], cwd=COLLECTOR, env=env, capture_output=True,
                       text=True, timeout=120)
    assert p.returncode == 0 and "not executing it again" in p.stdout


def test_dashboard_is_served_and_paths_cannot_escape(cloud):
    root, store, static, _ = cloud
    p, base = _start(store, root / "cache3", static)
    try:
        c, b = _req(base, "/")
        assert c == 200 and b"<title>Signal</title>" in b
        assert _req(base, "/app.js")[1] == b"console.log(1)"
        assert b"<title>Signal</title>" in _req(base, "/live-sandbox")[1]          # SPA fallback
        assert b"<title>Signal</title>" in _req(base, "/../../etc/passwd")[1]      # never outside the build
        c, h = _json(base, "/api/health")
        assert h["mode"] == "cloud" and h["commit"] == "test"
    finally:
        p.terminate()
        p.wait()


def test_concurrent_downloads_of_one_run_do_not_fail(cloud, tmp_path):
    """The dashboard asks for a run and its stages at once; both requests copy the run's outputs on first view."""
    import threading
    _, store, _, f = cloud
    rid, errors = f["a1"]["run_id"], []

    def pull():
        try:
            assert CL.download_prefix(CL.DirStore(str(store)), f"runs/{rid}/out", str(tmp_path / rid))
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=pull) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []
    assert (tmp_path / rid / "trace.json").exists() and [p.name for p in tmp_path.iterdir()] == [rid]
