#!/usr/bin/env python3
"""OBSERVER v2 — prediction ledger + calibration (Phase 3).

`observer predict` discipline: the AGENT does the reasoning (evidence → probability),
this enforces structure, logs every forecast, and scores calibration (Brier) once
forecasts resolve. A prediction with no track record is just a vibe — this gives it one.

Pattern adapted from RKiding/Awesome-finance-skills alphaear-predictor (agentic
forecast + adjustment); Kronos (its base model) is finance-OHLCV-only, so NOT used —
the model itself is the forecaster here, this is the accountability layer.

SCOPE: general (non-market) predictions only. For Polymarket forecasts use
`~/code/polymarket-bot/observer_scribe.py` — it captures full market state at write
time and is the only sanctioned writer for brier_ledger.jsonl.

TIMESTAMP INTEGRITY (v2, 2026-08-25): a 2026-07-04 audit of the sibling Polymarket
ledger found lookahead contamination — forecasts logged after the event resolved were
inflating the OBSERVER verdict. This file had the same hole: `ts` was caller-supplied
and defaulted to "", and nothing compared it to `resolve_by`. Now:
  * `ts` is stamped from the system clock at write time and cannot be forged.
  * Recording after `resolve_by` has passed is refused (O_PAST_DEADLINE).
  * Explicit backfill requires --backfill-reason and is marked tainted forever.
  * Tainted rows (no ts, backfilled, or ts > resolve_by) are EXCLUDED from the Brier
    score and reported separately. A score over self-timestamped, retroactively
    insertable rows is not evidence of calibration.

Ledger: ~/.openclaw/workspace/observer/state/forecasts.jsonl
        (override with OBSERVER_FORECAST_LEDGER for testing)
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
from datetime import datetime, timezone

LEDGER = os.path.expanduser(
    os.environ.get("OBSERVER_FORECAST_LEDGER",
                   "~/.openclaw/workspace/observer/state/forecasts.jsonl"))


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_day(s):
    """Parse a YYYY-MM-DD deadline into an aware end-of-day UTC datetime."""
    try:
        d = datetime.strptime(str(s)[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        return None
    return d.replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)


def _parse_ts(s):
    try:
        return datetime.fromisoformat(str(s))
    except (ValueError, TypeError):
        return None


def taint(r):
    """Why this row must not count toward calibration. None if clean.

    Mirrors _tainted() in polymarket-bot/brier_loop.py.
    """
    ts = _parse_ts(r.get("ts") or "")
    if ts is None:
        return "no_timestamp"
    if r.get("backfilled"):
        return "backfilled"
    by = _parse_day(r.get("resolve_by"))
    if by is not None and ts > by:
        return "post_deadline"
    return None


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
    """Max existing id + 1. Using len(rows)+1 collided whenever a line was deleted."""
    top = 0
    for r in rows:
        rid = str(r.get("id", ""))
        if rid.startswith("f") and rid[1:].isdigit():
            top = max(top, int(rid[1:]))
    return f"f{top+1:04d}"


def record(args):
    rows = _read()
    if not (0.0 <= args.p <= 1.0):
        print("error: --p must be a probability in [0,1]"); sys.exit(2)

    now = _now_iso()
    backfilled = False
    if args.ts:
        # Explicit backfill: permitted, but permanently marked and never scored.
        if not args.backfill_reason:
            print(json.dumps({"refused": "O_UNJUSTIFIED_BACKFILL",
                              "detail": "--ts overrides the write-time clock; "
                                        "pass --backfill-reason to justify it. "
                                        "The row will be marked backfilled and "
                                        "excluded from the Brier score."}))
            sys.exit(3)
        if _parse_ts(args.ts) is None:
            print(json.dumps({"refused": "O_BAD_TIMESTAMP",
                              "detail": f"--ts {args.ts!r} is not ISO-8601"}))
            sys.exit(3)
        ts, backfilled = args.ts, True
    else:
        ts = now

    # Lookahead guard: cannot open a forecast whose deadline already passed.
    by = _parse_day(args.by)
    if by is not None and _parse_ts(ts) > by:
        print(json.dumps({"refused": "O_PAST_DEADLINE",
                          "detail": f"resolve_by {args.by} is already past as of {ts}. "
                                    "A forecast recorded after its own deadline is "
                                    "not a forecast. Refusal is a correct outcome."}))
        sys.exit(3)

    rid = _next_id(rows)
    rec = {"id": rid, "ts": ts, "question": args.q, "prob": args.p,
           "resolve_by": args.by, "evidence": args.ev or [], "status": "open",
           "outcome": None}
    if backfilled:
        rec["backfilled"] = True
        rec["backfill_reason"] = args.backfill_reason
        rec["backfill_recorded_at"] = now
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    out = {"recorded": rid, "ts": ts, "prob": args.p, "resolve_by": args.by}
    if backfilled:
        out["backfilled"] = True
        out["warning"] = "marked backfilled — excluded from calibration"
    print(json.dumps(out))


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
    matches = [r for r in rows if r["id"] == args.id]
    if not matches:
        print(f"error: no forecast {args.id}"); sys.exit(1)
    if len(matches) > 1:
        print(json.dumps({"refused": "O_DUPLICATE_ID",
                          "detail": f"{len(matches)} rows share id {args.id}; "
                                    "refusing to mutate all of them. Repair the ledger."}))
        sys.exit(3)

    r = matches[0]
    if r["status"] == "resolved":
        print(json.dumps({"refused": "O_ALREADY_RESOLVED",
                          "detail": f"{args.id} resolved to {r['outcome']} already"}))
        sys.exit(3)

    r["status"] = "resolved"
    r["outcome"] = val
    r["resolved_at"] = _now_iso()
    _write_all(rows)
    out = {"resolved": args.id, "outcome": args.outcome}
    t = taint(r)
    if t:
        out["tainted"] = t
        out["warning"] = "row is tainted — resolved but excluded from calibration"
    print(json.dumps(out))


def calibration(args):
    resolved = [r for r in _read() if r["status"] == "resolved" and r["outcome"] is not None]
    if not resolved:
        print(json.dumps({"resolved": 0, "note": "no resolved forecasts yet"})); return

    clean, excluded = [], {}
    for r in resolved:
        t = taint(r)
        if t:
            excluded[t] = excluded.get(t, 0) + 1
        else:
            clean.append(r)

    if not clean:
        print(json.dumps({
            "resolved": len(resolved), "scored": 0, "brier_score": None,
            "excluded_tainted": excluded,
            "note": "every resolved row is tainted — nothing scoreable. "
                    "A Brier score over these would be meaningless.",
        }, indent=2))
        return

    brier = sum((r["prob"] - r["outcome"]) ** 2 for r in clean) / len(clean)
    buckets = {}
    for r in clean:
        b = int(min(r["prob"], 0.999) * 10) * 10  # 0,10,...,90 — half-open [b, b+10)
        buckets.setdefault(b, []).append(r["outcome"])
    cal = {f"{b}-{b+10}%": round(100 * sum(v) / len(v)) for b, v in sorted(buckets.items())}

    out = {"resolved": len(resolved), "scored": len(clean),
           "brier_score": round(brier, 4),
           "interpretation": "lower is better; 0.25=coinflip, <0.25 beats chance",
           "observed_rate_by_bucket": cal,
           "bucket_convention": "half-open [lo, hi)"}
    if excluded:
        out["excluded_tainted"] = excluded
    if len(clean) < 20:
        out["caveat"] = (f"n={len(clean)} is too small to be meaningful; "
                         "treat this as a smoke test, not a track record")
    print(json.dumps(out, indent=2))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("record"); pr.add_argument("--q", required=True); pr.add_argument("--p", type=float, required=True)
    pr.add_argument("--by", default="?"); pr.add_argument("--ev", nargs="*")
    pr.add_argument("--ts", default="", help="explicit backfill timestamp; requires "
                                             "--backfill-reason and taints the row")
    pr.add_argument("--backfill-reason", default="", help="justification for --ts")
    pr.set_defaults(func=record)
    pl = sub.add_parser("list"); pl.add_argument("--open", action="store_true"); pl.add_argument("--resolved", action="store_true")
    pl.set_defaults(func=list_cmd)
    prs = sub.add_parser("resolve"); prs.add_argument("id"); prs.add_argument("outcome"); prs.set_defaults(func=resolve)
    pc = sub.add_parser("calibration"); pc.set_defaults(func=calibration)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
