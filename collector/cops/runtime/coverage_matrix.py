"""
Question-level coverage matrix for the 18 COPs over a set of sandbox runs.

Every cell is read from what the run persisted: the question's answer and the COP's own presence,
sufficiency and reliability readings (finding.cop_specific.questions), and the limitations the COP recorded
for that question (finding.cop_specific.limitations: reason code, subject, detail). Nothing is scored here.

    python -m cops.runtime.coverage_matrix --runs DIR [DIR ...] --out docs/demo/COVERAGE_MATRIX
"""

import argparse
import json
import os

from .persistence import SQLiteStore
from .scenario_replay import _questions

UNCERTAIN_ANSWERS = {"INCONCLUSIVE", "UNDETERMINED", "BASELINE_INSUFFICIENT", "INSUFFICIENT_EVIDENCE"}


def cell(q, lims, stated=()):
    ans, suff = q.get("answer"), q.get("sufficiency")
    if ans in UNCERTAIN_ANSWERS or suff in ("INSUFFICIENT", "INCONCLUSIVE"):
        status = "INCONCLUSIVE"
    elif suff == "SUFFICIENT":
        status = "SUFFICIENT"
    else:
        status = "ANSWERED_NO_SUFFICIENCY_READING"
    seen, reasons = set(), []
    for x in lims:
        k = (x.get("reason_code"), x.get("subject"))
        if k in seen:
            continue
        seen.add(k)
        reasons.append({"reason_code": x.get("reason_code"), "subject": x.get("subject"), "kind": x.get("kind"),
                        "detail": (x.get("detail") or "")[:240]})
    return {"answer": ans, "presence": q.get("presence"), "sufficiency": suff, "reliability": q.get("reliability"),
            "status": status, "reasons": reasons, "stated": list(stated)[:2]}


def run_cells(run_dir):
    with open(os.path.join(run_dir, "trace.json")) as f:
        t = json.load(f)
    st = SQLiteStore(os.path.join(run_dir, "cops.sqlite"))
    out = {"run_id": t["run_id"], "scenario": t["scenario_id"], "variant": t["variant"], "cops": {}}
    for d in st.decisions(run_id=t["run_id"]):
        cs = d["finding"].get("cop_specific") or {}
        qs = _questions(cs)
        lims = cs.get("limitations") or []
        claims = [c.get("statement") or "" for c in d["finding"].get("claims") or []]
        out["cops"][d["cop"]] = {
            "label": d["interpretation"], "decision_status": d["decision_status"],
            "questions": {qid: cell(q if isinstance(q, dict) else {"answer": q},
                                    [x for x in lims if x.get("question") == qid],
                                    [c[:300] for c in claims if c.startswith(qid + " ")])
                          for qid, q in sorted(qs.items())}}
    return out


def build(run_dirs):
    runs = [run_cells(d) for d in run_dirs]
    cops = sorted({c for r in runs for c in r["cops"]})
    matrix = {}
    for c in cops:
        qids = sorted({q for r in runs for q in (r["cops"].get(c) or {}).get("questions", {})})
        matrix[c] = {q: {r["scenario"]: (r["cops"].get(c) or {}).get("questions", {}).get(q) for r in runs}
                     for q in qids}
    totals = {"questions": sum(len(v) for v in matrix.values()), "cells": 0, "SUFFICIENT": 0, "INCONCLUSIVE": 0,
              "ANSWERED_NO_SUFFICIENCY_READING": 0}
    for v in matrix.values():
        for row in v.values():
            for x in row.values():
                if x:
                    totals["cells"] += 1
                    totals[x["status"]] += 1
    return {"runs": [{k: r[k] for k in ("run_id", "scenario", "variant")} for r in runs],
            "labels": {r["scenario"]: {c: v["label"] for c, v in r["cops"].items()} for r in runs},
            "matrix": matrix, "totals": totals}


def markdown(m):
    sc = [r["scenario"].replace("scenario_", "").upper() for r in m["runs"]]
    keys = [r["scenario"] for r in m["runs"]]
    t = m["totals"]
    out = ["# 18-COP question-level coverage matrix", "",
           f"Runs: {', '.join(r['run_id'] for r in m['runs'])}.", "",
           f"{t['questions']} questions x {len(keys)} scenarios = {t['cells']} cells: {t['SUFFICIENT']} SUFFICIENT, "
           f"{t['INCONCLUSIVE']} INCONCLUSIVE, {t['ANSWERED_NO_SUFFICIENCY_READING']} answered without a "
           "sufficiency reading.", "",
           "Each cell is `answer (status)`; status is SUFFICIENT when the COP's own sufficiency reading is SUFFICIENT "
           "and the answer is not an uncertain one, INCONCLUSIVE when the answer is uncertain or the sufficiency is "
           "INSUFFICIENT/INCONCLUSIVE. The reasons column lists the limitation codes the COP recorded for that "
           "question in any scenario.", ""]
    for cop, qs in m["matrix"].items():
        out += [f"## {cop}", "", "| Q | " + " | ".join(sc) + " | Recorded reasons (code: subject) |",
                "|---|" + "---|" * len(sc) + "---|"]
        for q, row in qs.items():
            cells = []
            reasons = {}
            for k in keys:
                x = row.get(k)
                cells.append("—" if not x else f"{x['answer']} ({'OK' if x['status'] == 'SUFFICIENT' else 'INC' if x['status'] == 'INCONCLUSIVE' else 'n/r'})")
                for r in (x or {}).get("reasons", []):
                    reasons[f"{r['reason_code']}: {r['subject']}"] = 1
                if x and x["status"] == "INCONCLUSIVE" and not x.get("reasons"):
                    for st in x.get("stated") or []:
                        reasons["stated: " + st.split(": ", 1)[-1][:120]] = 1
            out.append(f"| {q} | " + " | ".join(cells) + " | " + "; ".join(list(reasons)[:5]) + " |")
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--out", required=True, help="path without extension; writes .json and .md")
    a = ap.parse_args(argv)
    m = build(a.runs)
    with open(a.out + ".json", "w") as f:
        json.dump(m, f, indent=1, default=str)
    with open(a.out + ".md", "w") as f:
        f.write(markdown(m))
    print(json.dumps(m["totals"]))


if __name__ == "__main__":
    main()
