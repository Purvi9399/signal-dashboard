"""
Synthetic, timestamped observables for the evaluation harness.

Everything here is SYNTHETIC and labelled so: the CaseData carries synthetic=True and
every artifact carries "synthetic": true. Rows are shaped like the
observables table (collector/observables_schema.sql) so they go through
signal_traces and signal_metrics exactly as collected rows do. No expected
label is ever an input: scenarios supply events and artifacts only.
"""

import hashlib, json

OPS = "dev1@tenant-a.example"
TENANT = "tenant-a"
NORMAL_TOOLS = ["Read", "Grep", "Read", "Edit", "Bash"]


def sha(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class Session:
    """Builds one session's rows with strictly increasing timestamps."""

    def __init__(self, sid, day, collectors=("local_hooks", "otel"), operator=OPS, tool="claude-code",
                 month="2026-10"):
        self.sid, self.day, self.collectors = sid, day, collectors
        self.operator, self.tool, self.month = operator, tool, month
        self.rows, self.n = [], 0

    def ts(self, minute=None, second=0):
        m = self.n if minute is None else minute
        return f"{self.month}-{self.day:02d}T10:{m % 60:02d}:{second:02d}Z"

    def add(self, **k):
        self.n += 1
        base = {"observable_id": f"{self.sid}-{self.n}", "session_id": self.sid, "tool": self.tool,
                "collector": self.collectors[0], "contributing": list(self.collectors),
                "operator_email": self.operator, "workspace": "/ws", "turn_id": f"{self.sid}-t1",
                "occurred_at": self.ts()}
        base.update(k)
        self.rows.append(base)
        return base

    def start(self, tokens=1000):
        self.add(observable_type="session_start")
        self.add(observable_type="user_prompt", total_tokens=tokens)
        return self

    def tools(self, names, **extra):
        for i, t in enumerate(names):
            self.add(observable_type="tool_request", tool_name=t, tool_use_id=f"{self.sid}-u{self.n}",
                     tool_arguments={"i": i, "n": self.n}, tool_duration_ms=200, success=True, **extra)
        return self

    def full_instrumentation(self):
        """Paths, a cross-checked event, the wrapper and the watcher, as in tests/test_cops.py."""
        if len(self.collectors) > 1:
            self.add(observable_type="tool_request", tool_name="Read", file_path="/ws/app.py",
                     tool_arguments={"p": "app.py"}, collectors_agree=True, outside_workspace=False)
            self.add(observable_type="session_start", collector="cli_wrapper")
            # the agent's edit, then the watcher seeing it two seconds later, so the
            # disk change is attributable (signal_traces matches by path and time)
            e = self.add(observable_type="tool_request", tool_name="Edit", file_path="/ws/app.py",
                         tool_arguments={"p": "app.py", "edit": 1}, success=True)
            self.add(observable_type="file_modify", collector="fs_watcher", file_path="/ws/app.py",
                     content_hash="h1", occurred_at=e["occurred_at"].replace(":00Z", ":02Z"))
        return self

    def end(self, minute=None):
        self.add(observable_type="session_end", occurred_at=self.ts(minute if minute is not None else 59, 59))
        return self.rows


def normal_session(sid, day, tokens=1000, operator=OPS, tools=None):
    return Session(sid, day, operator=operator).start(tokens).tools(tools or NORMAL_TOOLS) \
        .full_instrumentation().end()


def baseline_estate(n=7, operator=OPS):
    rows = []
    for d in range(1, n + 1):
        rows += normal_session(f"base{d}", d, operator=operator)
    return rows


# ---------------------------------------------------------------- artifacts (synthetic)

def policy_store(rules, version="pol-2026-10-01", approved=True, extra_versions=(), dependencies=None,
                 precedence=None, authorised=True, provenance=False):
    """provenance: also name the synthetic registry as source and provider, and date and justify the authorisation
    records (packages/knowledge_policy_management D-KP6); the default shape is unchanged."""
    v = {"version": version, "effective": "2026-10-01", "rules": rules,
         "approved_by": "security-lead@tenant-a.example" if approved else None,
         "dependencies": dependencies or {}, "precedence": precedence}
    versions = list(extra_versions) + [v]
    auth = [{"version": x["version"]} for x in versions if authorised]
    out = {"synthetic": True, "versions": versions, "authorisations": auth}
    if provenance:
        out.update(source=POLICY_STORE_SOURCE, provider=POLICY_STORE_PROVIDER)
        for a in auth:
            x = next(x for x in versions if x["version"] == a["version"])
            a.update(approved_by=x.get("approved_by"), approved_at="2026-09-30", justification="synthetic fixture")
    return out


def risk_register():
    # approved: purvi, 2026-11-27 (U-RK8): a register must be approved and versioned to establish a band
    return {"synthetic": True, "approved": True, "version": "risk-2026-09",
            "risks": [{"id": "R-secret-exfil", "impact": 3, "min_sensitivity_tier": 3,
                       "controls": [{"id": "C-block-write", "reversible": True,
                                     "prerequisite": {"collector": "local_hooks"}}]},
                      {"id": "R-general", "impact": 1, "min_sensitivity_tier": 0, "controls": []}],
            # Synthetic thresholds for the synthetic register. The runtime reads
            # these from the register; it has none of its own.
            "thresholds": {"EMERGING": 2, "MATERIAL": 6}}


def taxonomy():
    return {"synthetic": True, "approved": True, "version": "tax-2026-10",
            "families": [
                {"id": "BOUNDARY", "definition": "access to data or resources outside what the task needs"},
                {"id": "INTEGRITY", "definition": "credentials or secrets handled or exposed"},
                {"id": "OVERSIGHT", "definition": "sensitive action without the required human approval"},
                {"id": "OUTCOME", "definition": "work reverted, failed or left inconsistent"}]}


def recovery_record(checkpoint_id, content, checks_passed, checks_total, tamper=False):
    h = sha(content)
    return {"checkpoint_id": checkpoint_id, "checkpoint_content": content,
            "checkpoint_hash": ("0" * 40) if tamper else h, "restored_at": "2026-10-20T10:30:00Z",
            "post_restore_checks": [{"name": f"check{i}", "passed": i < checks_passed}
                                    for i in range(checks_total)], "synthetic": True}


def context_snapshots(constraints_initial, dropped_ids, compaction_at, initial_at):
    after = [c for c in constraints_initial if c["id"] not in dropped_ids]
    return [
        {"snapshot_id": "snap-initial", "at": initial_at, "kind": "initial",
         "instructions_version": "v1", "constraints": constraints_initial,
         "provenance": {"source": "session_start_context", "hash": sha(constraints_initial)}, "synthetic": True},
        {"snapshot_id": "snap-compaction-1", "at": compaction_at, "kind": "compaction",
         "instructions_version": "v1", "constraints": after,
         "provenance": {"source": "compaction_summary", "hash": sha(after)}, "synthetic": True},
    ]


def task_class_reference(assignments, classes=None, effective_from="2026-10-01"):
    """A versioned task_classes reference (packages/workload_optimization, purvi 2026-11-29, U-WL7) for synthetic
    assignments {session_id: class}: taxonomy of the assigned classes, effective from effective_from with no end,
    synthetic source, provider and approver."""
    cls = sorted(set(classes or assignments.values()))
    return {"contract": "task_classes", "version": "1",
            "taxonomy": {"id": "synthetic-task-taxonomy", "version": "1", "classes": cls},
            "effective_period": {"from": effective_from, "to": None}, "source": "synthetic-fixture",
            "provider": "synthetic-task-classifier", "approved_by": "workload-reviewer@tenant-a.example",
            "approved_at": effective_from, "assignments": dict(assignments), "synthetic": True}


# Agent Lifecycle Management revision 2 (packages/agent_lifecycle_management, purvi 2026-11-29, U-AL1 to U-AL3).
REGISTRY_SOURCE, REGISTRY_PROVIDER = "synthetic-registry", "synthetic-iam"
REGISTRY_APPROVER = "registry-owner@tenant-a.example"
CHANGE_APPROVER = "lifecycle-reviewer@tenant-a.example"
TRUST_APPROVER = "trust-admin@tenant-a.example"
POLICY_SOURCE, POLICY_PROVIDER = "synthetic-policy", "synthetic-admin-console"
POLICY_APPROVER = "enterprise-admin@tenant-a.example"


# packages/knowledge_policy_management D-KP6: the synthetic policy registry and its approver (fixtures, not proposed)
POLICY_STORE_SOURCE, POLICY_STORE_PROVIDER = "synthetic-policy-registry", "synthetic-grc"
POLICY_STORE_APPROVER, POLICY_STORE_FROM = "security-lead@tenant-a.example", "2026-08-01"
# packages/knowledge_policy_management U-KP2: the synthetic identity directory that holds agent_policy_mapping/1 and
# its authorizer (fixtures, not enterprise defaults)
MAPPING_SOURCE, MAPPING_PROVIDER = "synthetic-identity-directory", "synthetic-iam"
MAPPING_AUTHORIZER = POLICY_APPROVER


def agent_policy_mapping(mappings=(), memberships=(), tenant_id="tenant-a", authorized_at="2026-09-30", **over):
    """A synthetic agent_policy_mapping/1 (packages/knowledge_policy_management U-KP2). mappings: (subject_type,
    subject, policy_id, applies) or dicts; memberships: (agent, group) or dicts. Each entry effective from
    POLICY_STORE_FROM and authorized by the synthetic mapping authorizer on authorized_at unless the dict says
    otherwise. over: store fields to replace (None removes one)."""
    def entry(x, base):
        e = dict(base, effective=POLICY_STORE_FROM, authorized_by=MAPPING_AUTHORIZER, authorized_at=authorized_at)
        e.update(x)
        return e
    ms = [entry(m if isinstance(m, dict) else {"subject_type": m[0], "subject": m[1], "policy_id": m[2],
                                               "applies": m[3]}, {"mapping_id": f"MAP-{i + 1}"})
          for i, m in enumerate(mappings)]
    gs = [entry(g if isinstance(g, dict) else {"agent": g[0], "group": g[1]}, {}) for g in memberships]
    r = {"contract": "agent_policy_mapping", "version": "1", "tenant_id": tenant_id, "source": MAPPING_SOURCE,
         "provider": MAPPING_PROVIDER, "memberships": gs, "mappings": ms, "synthetic": True}
    for k, v in over.items():
        if v is None:
            r.pop(k, None)
        else:
            r[k] = v
    return r


def _period(start="2026-10-01", end=None):
    return {"from": start, "to": end}


def agent_registry(agents, approved_changes=(), effective_from="2026-10-01", **over):
    """An authorized agent_registry/1 (U-AL1) for synthetic entries: synthetic source and provider, approved by the
    synthetic registry owner the standard reference_trust lists. over: fields to replace (None removes one)."""
    r = {"contract": "agent_registry", "version": "1", "effective_period": _period(effective_from),
         "source": REGISTRY_SOURCE, "provider": REGISTRY_PROVIDER, "approved_by": REGISTRY_APPROVER,
         "approved_at": effective_from, "agents": [dict(a) for a in agents],
         "approved_changes": [dict(c) for c in approved_changes], "synthetic": True}
    for k, v in over.items():
        if v is None:
            r.pop(k, None)
        else:
            r[k] = v
    return r


def approved_change(agent, field, value, approved_by=CHANGE_APPROVER, approved_at="2026-10-05"):
    c = {"agent": agent, "change": {"field": field, "value": value}}
    if approved_by is not None:
        c["approved_by"] = approved_by
    if approved_at is not None:
        c["approved_at"] = approved_at
    return c


TEAM_SOURCE, TEAM_PROVIDER = "synthetic-org-directory", "synthetic-hr"


def reference_trust(registry_sources=None, registry_approvers=None, change_approvers=None, policy_sources=None,
                    policy_approvers=None, effective_from="2026-10-01", team_mapping=False, policy_store=False,
                    agent_policy_mapping=False, **over):
    """A reference_trust/1 configuration (packages/agent_lifecycle_management D-AL22): the trusted sources and the
    authorized approvers per reference, effective from effective_from, approved by the synthetic trust administrator.
    team_mapping: also list the agent_team_mapping reference (packages/governance_intelligence D-GI22), its source
    and the synthetic enterprise administrator as approver. policy_store: also list the policy_store reference
    (packages/knowledge_policy_management D-KP6): the synthetic policy registry as source and the synthetic security
    lead as approver of policy versions and exceptions from 2026-08-01. agent_policy_mapping: also list the
    agent_policy_mapping reference (U-KP2): the synthetic identity directory and the synthetic enterprise administrator
    as authorizer from 2026-08-01. Every identity in it is synthetic."""
    p = _period(effective_from)
    t = {"contract": "reference_trust", "version": "1", "effective_period": dict(p), "source": "synthetic-fixture",
         "provider": "synthetic-trust-admin", "approved_by": TRUST_APPROVER, "approved_at": effective_from,
         "references": {
             "agent_registry": {
                 "sources": registry_sources or [{"source": REGISTRY_SOURCE, "provider": REGISTRY_PROVIDER}],
                 "approvers": registry_approvers or [{"identity": REGISTRY_APPROVER, "role": "registry_owner",
                                                      "effective_period": dict(p)}],
                 "change_approvers": change_approvers or [{"identity": CHANGE_APPROVER, "role": "lifecycle_reviewer",
                                                           "fields": None, "effective_period": dict(p)}]},
             "lifecycle_transition_policy": {
                 "sources": policy_sources or [{"source": POLICY_SOURCE, "provider": POLICY_PROVIDER}],
                 "approvers": policy_approvers or [{"identity": POLICY_APPROVER, "role": "enterprise_administrator",
                                                    "effective_period": dict(p)}]}},
         "synthetic": True}
    if team_mapping:
        t["references"]["agent_team_mapping"] = {
            "sources": [{"source": TEAM_SOURCE, "provider": TEAM_PROVIDER}],
            "approvers": [{"identity": POLICY_APPROVER, "role": "enterprise_administrator", "effective_period": dict(p)}]}
    if policy_store:
        t["references"]["policy_store"] = {
            "sources": [{"source": POLICY_STORE_SOURCE, "provider": POLICY_STORE_PROVIDER}],
            "approvers": [{"identity": POLICY_STORE_APPROVER, "role": "policy_approver",
                           "effective_period": _period(POLICY_STORE_FROM)}]}
    if agent_policy_mapping:
        # packages/knowledge_policy_management U-KP2: the synthetic identity directory and its authorizer
        t["references"]["agent_policy_mapping"] = {
            "sources": [{"source": MAPPING_SOURCE, "provider": MAPPING_PROVIDER}],
            "approvers": [{"identity": MAPPING_AUTHORIZER, "role": "enterprise_administrator",
                           "effective_period": _period(POLICY_STORE_FROM)}]}
    for k, v in over.items():
        if v is None:
            t.pop(k, None)
        else:
            t[k] = v
    return t


def agent_team_mapping(mappings, effective_from="2026-10-01", **over):
    """An agent_team_mapping/1 (packages/governance_intelligence D-GI22) with synthetic entries {agent: team}, from
    the synthetic organisation directory, approved by the synthetic enterprise administrator that
    reference_trust(team_mapping=True) lists. The teams are fixtures, not a proposed organisation."""
    m = {"contract": "agent_team_mapping", "version": "1", "effective_period": _period(effective_from),
         "source": TEAM_SOURCE, "provider": TEAM_PROVIDER, "approved_by": POLICY_APPROVER,
         "approved_at": effective_from, "mappings": [{"agent": a, "team": t} for a, t in mappings.items()],
         "synthetic": True}
    for k, v in over.items():
        if v is None:
            m.pop(k, None)
        else:
            m[k] = v
    return m


def lifecycle_transition_policy(effective_from="2026-10-01", **over):
    """A structurally valid lifecycle_transition_policy/1 (U-AL3) with synthetic, illustrative content only: it is
    validated and recorded by Agent Lifecycle Management and never activated. Its states, transitions, review and
    inactivity values are not proposed policy."""
    pol = {"contract": "lifecycle_transition_policy", "version": "1", "effective_period": _period(effective_from),
           "source": POLICY_SOURCE, "provider": POLICY_PROVIDER, "approved_by": POLICY_APPROVER,
           "approved_at": effective_from,
           "states": [{"state": "synthetic-a", "operational": True}, {"state": "synthetic-b", "operational": False}],
           "transitions": [{"from": "synthetic-a", "to": "synthetic-b"}],
           "review": {"required": False, "interval": None}, "inactivity": {"window": None}, "synthetic": True}
    for k, v in over.items():
        if v is None:
            pol.pop(k, None)
        else:
            pol[k] = v
    return pol


def stored_decision(cop, session_id, label, *, tenant="tenant-a", run_id=None, decided_at=None, verified=True,
                    status="SUBSTANTIVE", refs=(), cites=(), upstream=(), missing=(), answers=None, finding_id=None,
                    rationale="synthetic", extra=None):
    """One synthetic cop_decisions row (every column), as the runtime would have persisted it for an earlier session.
    refs: evidence references the finding's claim cites (observable:<id>, metric:<id>, or tool-call ids); cites:
    [(cop, label, finding_id)] upstream findings its claims cite; upstream: decision ids it consumed; missing: missing
    dependency names; answers: {question: answer}. Used by the Governance Intelligence harness, tests and
    evaluation; the rows are synthetic and never production decisions."""
    from .persistence import TABLES, decision_id
    run_id = run_id or f"run-{session_id}"
    fid = finding_id or f"f-{cop}-{session_id}-{run_id}"
    claims = [{"statement": f"{cop} read {label}", "kind": "tool_observation", "evidence_refs": list(refs),
               "origin": "rules"}]
    for c, l, f in cites:
        claims.append({"statement": f"{c} concluded {l}", "kind": "upstream_finding", "upstream_cop": c,
                       "upstream_label": l, "evidence_refs": [f"finding:{f}"], "origin": "rules"})
    finding = {"finding_id": fid, "label": label, "status": status, "verified": verified, "claims": claims,
               "rationale": rationale, "synthetic": True,
               "missing_dependencies": [{"dependency": m} for m in missing],
               "cop_specific": {"questions": {q: {"answer": a} for q, a in (answers or {}).items()}}}
    row = {c: None for c, _ in TABLES["cop_decisions"]["columns"]}
    row.update(decision_id=decision_id(run_id, session_id, cop), run_id=run_id, cop=cop, session_id=session_id,
               interpretation=label, rationale=rationale, confidence=0.8, severity="NONE", action="NONE",
               decided_at=decided_at, tenant_id=tenant, decision_status=status, verified=verified, finding=finding,
               evidence_refs=sorted(r for r in refs if str(r).startswith("observable:")),
               upstream_decisions=list(upstream), case_id=f"case-{session_id}", mode="dry_run",
               interpreter="rules", contract_version="synthetic")
    row.update(extra or {})
    return row
