"""
Cloud execution for the Live sandbox (GCP staging): durable run records in object storage and one Cloud Run Job
execution per run. The chain itself is unchanged: a job runs exactly what live_api.Worker.execute runs
(scenario_replay.run_scenario inside the sandbox enterprise) on its own /tmp, then uploads the run's files.

Objects (bucket, or a local directory for tests):
    runs/<run_id>/run.json                 run record; written by the API at creation, then by the job only
    runs/<run_id>/stages/<seq>.json        one object per stage event, never rewritten (single writer: the job)
    runs/<run_id>/out/<path>               the run directory the driver wrote (trace.json, cops.sqlite, raw/...)
    idem/<sha256(key)>.json                idempotency marker, created only if absent
    enterprise/<tenant>/<history_version>.tar.gz   the tenant's frozen history (built once, by one job)

A COMPLETED run's outputs are immutable, so the API caches them locally and serves them with the existing readers.
"""

import calendar
import hashlib
import io
import json
import os
import shutil
import tarfile
import time


class Exists(Exception):
    pass


# ------------------------------------------------------------------ stores

class DirStore:
    """Object-store semantics on a local directory (tests and local runs)."""

    def __init__(self, root):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def _p(self, key):
        p = os.path.join(self.root, key)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p

    def put(self, key, data, if_absent=False):
        p = self._p(key)
        if if_absent:
            try:
                fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                raise Exists(key)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            return
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)

    def get(self, key):
        p = os.path.join(self.root, key)
        if not os.path.exists(p):
            return None
        with open(p, "rb") as f:
            return f.read()

    def list(self, prefix):
        base = os.path.join(self.root, prefix)
        if os.path.isfile(base):                 # an exact key is its own prefix, as in GCS
            return [prefix]
        out = []
        if os.path.isdir(base):
            for d, _, fs in os.walk(base):
                out += [os.path.relpath(os.path.join(d, f), self.root) for f in fs if not f.endswith(".tmp")]
        return sorted(out)

    def delete(self, key):
        p = os.path.join(self.root, key)
        if os.path.exists(p):
            os.remove(p)


class GCSStore:
    def __init__(self, bucket):
        from google.cloud import storage
        self.bucket = storage.Client().bucket(bucket)

    def put(self, key, data, if_absent=False):
        from google.api_core.exceptions import PreconditionFailed
        b = self.bucket.blob(key)
        try:
            b.upload_from_string(data, if_generation_match=0 if if_absent else None)
        except PreconditionFailed:
            raise Exists(key)

    def get(self, key):
        from google.api_core.exceptions import NotFound
        try:
            return self.bucket.blob(key).download_as_bytes()
        except NotFound:
            return None

    def list(self, prefix):
        return sorted(b.name for b in self.bucket.client.list_blobs(self.bucket, prefix=prefix))

    def delete(self, key):
        from google.api_core.exceptions import NotFound
        try:
            self.bucket.blob(key).delete()
        except NotFound:
            pass


def store_from_env():
    url = os.environ.get("SIGNAL_RUN_STORE", "")
    if url.startswith("gs://"):
        return GCSStore(url[5:].strip("/"))
    if url.startswith("dir://"):
        return DirStore(url[6:])
    return None


def _j(data):
    return json.dumps(data, default=str, indent=None).encode()


# ------------------------------------------------------------------ run registry

class CloudRegistry:
    """Same interface as live_api.Registry, backed by an object store."""

    def __init__(self, store, stages, run_kind, now, new_run_id, stale_after_s=1800):
        self.s, self.STAGES, self.run_kind, self.now, self.new_run_id = store, stages, run_kind, now, new_run_id
        self.stale_after_s = stale_after_s
        self._seq = {}

    def create(self, scenario, variant, idem=None):
        rid = self.new_run_id()
        if idem:
            k = "idem/" + hashlib.sha256(idem.encode()).hexdigest() + ".json"
            try:
                self.s.put(k, _j({"run_id": rid}), if_absent=True)
            except Exists:
                prev = json.loads(self.s.get(k))["run_id"]
                for _ in range(20):                     # the creator may still be writing run.json
                    r = self.get(prev)
                    if r:
                        return r, False
                    time.sleep(0.25)
                return self.get(prev), False
        row = {"run_id": rid, "scenario": scenario, "scenario_id": None, "variant": variant,
               "run_kind": self.run_kind, "status": "QUEUED", "created_at": self.now(), "started_at": None,
               "finished_at": None, "error": None, "session_id": None, "tenant_id": None, "execution": None}
        self.s.put(f"runs/{rid}/run.json", _j(row), if_absent=True)
        return self.get(rid), True

    def _raw(self, rid):
        b = self.s.get(f"runs/{rid}/run.json")
        return json.loads(b) if b else None

    def get(self, rid):
        r = self._raw(rid)
        if r is None:
            return None
        stages = {s: {"state": "PENDING"} for s in self.STAGES}
        for e in self.stage_events(rid):
            if e["state"] == "ACTION":
                continue
            s = stages.setdefault(e["stage"], {})
            s["state"] = e["state"]
            s["started_at" if e["state"] == "RUNNING" else "finished_at"] = e["at"]
            if e["detail"]:
                s["detail"] = e["detail"]
        r["stages"] = stages
        ex = self.s.get(f"runs/{rid}/execution.json")      # written by the launcher; the job owns run.json
        if ex:
            r["execution"] = json.loads(ex).get("execution")
        if r["status"] in ("QUEUED", "RUNNING") and self._age(r) > self.stale_after_s:
            r["status"], r["error"] = "FAILED", (f"no result after {self.stale_after_s}s: the job execution "
                                                 f"{r.get('execution')} did not report back")
        return r

    def _age(self, r):
        return time.time() - calendar.timegm(time.strptime(r.get("started_at") or r["created_at"],
                                                            "%Y-%m-%dT%H:%M:%SZ"))

    def list(self, limit=50):
        keys = [k for k in self.s.list("runs/") if k.endswith("/run.json")]
        rows = [self.get(k.split("/")[1]) for k in sorted(keys, reverse=True)[:limit]]
        return sorted([r for r in rows if r], key=lambda r: (r["created_at"], r["run_id"]), reverse=True)

    def set(self, rid, **kv):
        r = self._raw(rid)
        r.update(kv)
        self.s.put(f"runs/{rid}/run.json", _j(r))

    def set_execution(self, rid, name):
        self.s.put(f"runs/{rid}/execution.json", _j({"execution": name, "at": self.now()}))

    def stage(self, rid, stage, state, detail):
        seq = self._seq.get(rid)
        if seq is None:
            seq = len(self.s.list(f"runs/{rid}/stages/"))
        seq += 1
        self._seq[rid] = seq
        self.s.put(f"runs/{rid}/stages/{seq:06d}.json",
                   _j({"seq": seq, "at": self.now(), "stage": stage, "state": state, "detail": detail}),
                   if_absent=True)

    def stage_events(self, rid, after=0):
        out = []
        for k in self.s.list(f"runs/{rid}/stages/"):
            n = int(os.path.basename(k).split(".")[0])
            if n > after:
                out.append(json.loads(self.s.get(k)))
        return sorted(out, key=lambda e: e["seq"])


# ------------------------------------------------------------------ run outputs

def upload_dir(store, local, prefix):
    for d, _, fs in os.walk(local):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                store.put(f"{prefix}/{os.path.relpath(p, local)}", fh.read())


def download_prefix(store, prefix, local):
    """Copy every object under prefix into local (atomically: a partial copy is never left in place).
    Safe under concurrent calls for the same run (the dashboard asks for a run and its stages at once): each call
    downloads into its own temporary directory, and the first complete copy wins. Only used for COMPLETED runs,
    whose outputs are immutable, so the copies are identical."""
    import tempfile
    parent = os.path.dirname(os.path.abspath(local))
    os.makedirs(parent, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=os.path.basename(local) + ".part-", dir=parent)
    try:
        n = 0
        for k in store.list(prefix + "/"):
            dst = os.path.join(tmp, os.path.relpath(k, prefix))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(store.get(k))
            n += 1
        if not n:
            return False
        if os.path.isdir(local):
            return True                      # another request finished the same copy first
        try:
            os.rename(tmp, local)
        except OSError:
            if not os.path.isdir(local):
                raise
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ tenant history (built once)

def history_key(tenant, version):
    return f"enterprise/{tenant}/{version}.tar.gz"


def fetch_or_build_history(store, root, tenant, version, tenant_dir, build, wait_s=900):
    """Make root's tenant history match the stored archive, building and uploading it if no job has yet.
    Returns True if this call built it."""
    key, lock = history_key(tenant, version), history_key(tenant, version) + ".lock"

    def extract(data):
        shutil.rmtree(tenant_dir, ignore_errors=True)
        os.makedirs(os.path.dirname(tenant_dir), exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            t.extractall(os.path.dirname(tenant_dir), filter="data")

    data = store.get(key)
    if data:
        extract(data)
        return False
    try:
        store.put(lock, _j({"at": time.time()}), if_absent=True)
    except Exists:
        t0 = time.time()
        while time.time() - t0 < wait_s:
            time.sleep(5)
            data = store.get(key)
            if data:
                extract(data)
                return False
        raise TimeoutError(f"tenant history {key} was being built by another run and did not appear")
    try:
        build()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            t.add(tenant_dir, arcname=os.path.basename(tenant_dir))
        store.put(key, buf.getvalue(), if_absent=True)
        return True
    finally:
        store.delete(lock)


# ------------------------------------------------------------------ job launcher

class JobLauncher:
    """Starts one Cloud Run Job execution per run (replaces the in-process Worker thread in the cloud)."""

    def __init__(self, reg, project, region, job):
        self.reg, self.url = reg, (f"https://run.googleapis.com/v2/projects/{project}/locations/{region}/"
                                   f"jobs/{job}:run")

    def submit(self, rid):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        body = {"overrides": {"containerOverrides": [{"env": [{"name": "RUN_ID", "value": rid}]}],
                              "taskCount": 1}}
        try:
            r = AuthorizedSession(creds).post(self.url, json=body, timeout=30)
            r.raise_for_status()
            op = r.json()
            self.reg.set_execution(rid, (op.get("metadata") or {}).get("name") or op.get("name"))
        except Exception as e:  # noqa: BLE001 - recorded on the run
            self.reg.set(rid, status="FAILED", finished_at=self.reg.now(),
                         error=f"could not start the runner job: {type(e).__name__}: {e}")

    def start(self):
        pass


class ProcessLauncher:
    """Local stand-in for Cloud Run Jobs (tests): one separate process per run, with its own sandbox directory,
    sharing nothing with the API but the store."""

    def __init__(self, reg, workdir):
        self.reg, self.workdir = reg, workdir

    def submit(self, rid):
        import subprocess
        import sys
        import tempfile
        env = {**os.environ, "RUN_ID": rid, "SIGNAL_SANDBOX_DIR": tempfile.mkdtemp(prefix="signal-job-")}
        p = subprocess.Popen([sys.executable, "-m", "cops.runner_job"], cwd=self.workdir, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.reg.set_execution(rid, f"local-process-{p.pid}")

    def start(self):
        pass
