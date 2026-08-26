#!/usr/bin/env python3
"""OBSERVER v2 — prediction ledger + calibration (Phase 3).

`observer predict` discipline: the AGENT does the reasoning (evidence → probability),
this enforces structure, logs every forecast, and scores calibration (Brier) once
forecasts resolve. A prediction with no track record is just a vibe — this gives it one.

Pattern adapted from RKiding/Awesome-finance-skills alphaear-predictor (agentic
forecast + adjustment); Kronos (its base model) is finance-OHLCV-only, so NOT used —
the model itself is the forecaster here, this is the accountability layer.

Ledger: ~/.openclaw/workspace/observer/state/forecasts.jsonl
CLI:
  forecast.py record --q "<question>" --p 0.62 --by 2026-06-30 --ev "bullet" "bullet"
  forecast.py list [--open|--resolved]
  forecast.py resolve <id> <yes|no>
  forecast.py calibration
"""
import argparse
import json
import os
import sys

LEDGER = os.path.expanduser("~/.openclaw/workspace/observer/state/forecasts.jsonl")


def _read():
    if not os.path.exists(LEDGER):
        return []
    out = []
    for line in open(LEDGER, encoding="utf-8"):
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _write_all(rows):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def _next_id(rows):
    return f"f{len(rows)+1:04d}"


def record(args):
    rows = _read()
    if not (0.0 <= args.p <= 1.0):
        print("error: --p must be a probability in [0,1]"); sys.exit(2)
    rid = _next_id(rows)
    rec = {"id": rid, "ts": args.ts, "question": args.q, "prob": args.p,
           "resolve_by": args.by, "evidence": args.ev or [], "status": "open",
           "outcome": None}
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps({"recorded": rid, "prob": args.p, "resolve_by": args.by}))


def list_cmd(args):
    rows = _read()
    if args.open:
        rows = [r for r in rows if r["status"] == "open"]
    if args.resolved:
        rows = [r for r in rows if r["status"] == "resolved"]
    for r in rows:
        mark = {"open": "·", "resolved": "✓"}.get(r["status"], "?")
        oc = "" if r["outcome"] is None else f" -> {r['outcome']}"
        print(f"{mark} {r['id']}  p={r['prob']:.2f}  by {r.get('resolve_by','?')}{oc}  {r['question'][:70]}")
    print(f"({len(rows)} forecasts)")


def resolve(args):
    rows = _read()
    val = {"yes": 1, "no": 0}.get(args.outcome.lower())
    if val is None:
        print("error: outcome must be yes|no"); sys.exit(2)
    hit = False
    for r in rows:
        if r["id"] == args.id:
            r["status"] = "resolved"; r["outcome"] = val; hit = True
    if not hit:
        print(f"error: no forecast {args.id}"); sys.exit(1)
    _write_all(rows)
    print(json.dumps({"resolved": args.id, "outcome": args.outcome}))


def calibration(args):
    rows = [r for r in _read() if r["status"] == "resolved" and r["outcome"] is not None]
    if not rows:
        print(json.dumps({"resolved": 0, "note": "no resolved forecasts yet"})); return
    brier = sum((r["prob"] - r["outcome"]) ** 2 for r in rows) / len(rows)
    # crude calibration buckets
    buckets = {}
    for r in rows:
        b = int(min(r["prob"], 0.999) * 10) * 10  # 0,10,...,90
        buckets.setdefault(b, []).append(r["outcome"])
    cal = {f"{b}-{b+9}%": round(100 * sum(v) / len(v)) for b, v in sorted(buckets.items())}
    print(json.dumps({"resolved": len(rows), "brier_score": round(brier, 4),
                      "interpretation": "lower is better; 0.25=coinflip, <0.25 beats chance",
                      "observed_rate_by_bucket": cal}, indent=2))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("record"); pr.add_argument("--q", required=True); pr.add_argument("--p", type=float, required=True)
    pr.add_argument("--by", default="?"); pr.add_argument("--ev", nargs="*"); pr.add_argument("--ts", default="")
    pr.set_defaults(func=record)
    pl = sub.add_parser("list"); pl.add_argument("--open", action="store_true"); pl.add_argument("--resolved", action="store_true")
    pl.set_defaults(func=list_cmd)
    prs = sub.add_parser("resolve"); prs.add_argument("id"); prs.add_argument("outcome"); prs.set_defaults(func=resolve)
    pc = sub.add_parser("calibration"); pc.set_defaults(func=calibration)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
