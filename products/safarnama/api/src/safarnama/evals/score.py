"""Scoring a recorded evaluation run: deterministic, offline, free. CI and the Quality page run only this.

A *run* is what `python -m safarnama.evals` recorded for every golden case: the plan as the traveller would see it
(stops, pins, routes, schedule checks), the guide's cost estimate, timings, and every model call's metadata (task,
model, tokens, latency; never the prompt or the answer). Scoring it needs no network and no model.

Metrics, per plan and aggregated (rates with 95% Wilson intervals, times as p50 / p95):

* valid: the plan finished with every requested day, each with at least one stop;
* repaired: a planner reply had to be salvaged or re-asked (cut-off JSON, missing days, invalid JSON);
* pin rate: mappable stops (not meals added by the map, not "Breakfast at hotel" moments) with a real map pin;
* unverified places: mappable stops found neither on OpenStreetMap nor on Wikidata (possibly invented);
* nested or repeated: pairs of stops that are one visit (a peak inside a park, the same place twice) still in the plan;
* feasible: no overlapping, too-late or closed-at-visit stop, no leg over 5 hours, no day over 16 hours;
* budget: the guide's estimate (at the trip's stay level) against the stated budget: within, or over by how much;
* time to a full plan, time to a guide, tokens and USD per trip (list prices, also on a free tier).
"""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any

from appcore.llm.prices import usd_of as usd
from safarnama import stops, travel

HERE = Path(__file__).parent
RUNS = HERE / "runs"

LONGEST_LEG_MIN = 300
LONGEST_DAY_MIN = 16 * 60
BAD_ISSUES = ("overlap", "late", "closed")


def golden() -> dict[str, Any]:
    return json.loads((HERE / "golden.json").read_text(encoding="utf-8"))


def wilson(passed: int, n: int, z: float = 1.96) -> list[float]:
    if n <= 0:
        return [0.0, 1.0]
    p = passed / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def _mappable(a: dict[str, Any]) -> bool:
    return (a.get("kind") != "transit" and not a.get("placeless") and not a.get("added")
            and not stops.placeless(a.get("name", "")))  # fmt: skip


def _day_minutes(day: dict[str, Any]) -> int:
    acts = day.get("activities") or []
    if not acts:
        return 0
    start = travel.to_min(acts[0].get("time", "09:00"))
    end = max(travel.to_min(a.get("time", "09:00")) + int(a.get("duration_min") or 60) for a in acts)
    return end - start


def refused(case: dict[str, Any]) -> bool:
    """The free tier had no model for this case (quota): not a measurement of the planner, so it isn't scored."""
    return not case.get("ok") and "NoCompatibleModelError" in str(case.get("error") or "")


def plan_metrics(case: dict[str, Any]) -> dict[str, Any]:
    """Everything measured about one recorded plan."""
    trip = case.get("trip") or {}
    days = trip.get("days") or []
    calls = case.get("calls") or []
    want_days = int(case.get("days_requested") or len(days) or 1)
    valid = bool(case.get("ok")) and len(days) == want_days and all(d.get("activities") for d in days)
    mappable = [a for d in days for a in d.get("activities", []) if _mappable(a)]
    pinned = [a for a in mappable if a.get("lat") is not None]
    unverified = [a["name"] for a in mappable if a.get("lat") is None and not a.get("verified")]
    town = ((trip.get("city") or {}).get("name")) or ""
    nested = stops.nested_pairs(days, town)
    problems: list[str] = []
    for d in days:
        kinds = [i.get("type") if isinstance(i, dict) else i for i in d.get("issues") or []]
        problems += [f"day {d.get('day')}: {k}" for k in kinds if k in BAD_ISSUES]
        legs = (d.get("route") or {}).get("legs") or []
        if any((leg.get("peak_minutes") or leg.get("minutes") or 0) > LONGEST_LEG_MIN for leg in legs):
            problems.append(f"day {d.get('day')}: a leg over {LONGEST_LEG_MIN // 60} h")
        if _day_minutes(d) > LONGEST_DAY_MIN:
            problems.append(f"day {d.get('day')}: over 16 h")
    est = case.get("estimate") or {}
    budget = est.get("budget")
    over_pct = None
    if budget and est.get("lo") is not None and est.get("hi") is not None:
        mid = (est["lo"] + est["hi"]) / 2
        over_pct = round((mid - budget) / budget * 100, 1)
    plan_calls = [c for c in calls if c.get("task") == "tripweaver.plan"]
    repaired = bool((case.get("repairs") or {}).get("salvaged") or (case.get("repairs") or {}).get("retried")
                    or len(plan_calls) > 1)  # fmt: skip
    trap_over = (case.get("expect") or {}).get("budget") == "over"
    return {
        "id": case["id"], "valid": valid, "repaired": repaired, "error": case.get("error"),
        "mappable": len(mappable), "pinned": len(pinned), "unverified": unverified, "nested": nested,
        "folded": len(trip.get("folded") or []), "feasible": valid and not problems, "problems": problems,
        "budget": budget, "over_pct": over_pct, "within_budget": None if over_pct is None else over_pct <= 0,
        "flagged_over": est.get("status") in ("over", "tight") if trap_over else None, "trap_over": trap_over,
        "plan_ms": case.get("plan_ms"), "guide_ms": case.get("guide_ms"),
        "tokens": sum((c.get("input_tokens") or 0) + (c.get("output_tokens") or 0) for c in calls),
        "usd": round(sum(usd(c) for c in calls), 6),
        "models": sorted({c.get("model") for c in calls if c.get("model")}),
    }  # fmt: skip


def _q(values: list[float], p: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(sorted(values), n=100, method="inclusive")[int(p * 100) - 1]


def _rate(k: int, n: int) -> dict[str, Any]:
    return {"value": round(k / n, 3) if n else None, "k": k, "n": n, "ci95": wilson(k, n)}


def passes(m: dict[str, Any]) -> bool:
    """One plan good enough to hand a traveller: valid, at least 80% of places pinned, nothing invented, no nested or
    repeated stops, a feasible schedule, and within budget (or, for a budget that can't work, honestly flagged)."""
    pin_ok = m["mappable"] == 0 or m["pinned"] / m["mappable"] >= 0.8
    money_ok = m["flagged_over"] if m["trap_over"] else m["within_budget"] in (None, True)
    return bool(m["valid"] and pin_ok and not m["unverified"] and not m["nested"] and m["feasible"] and money_ok)


def summarise(run: dict[str, Any]) -> dict[str, Any]:
    """A whole run → the numbers the Quality page and the launch report show."""
    per = [plan_metrics(c) for c in run["cases"] if not refused(c)]
    unmeasured = [c["id"] for c in run["cases"] if refused(c)]
    n = len(per)
    ok = [m for m in per if m["valid"]]
    mappable = sum(m["mappable"] for m in ok)
    pinned = sum(m["pinned"] for m in ok)
    unverified = sum(len(m["unverified"]) for m in ok)
    budgeted = [m for m in ok if m["over_pct"] is not None and not m["trap_over"]]
    traps = [m for m in per if m["trap_over"]]
    plan_ms = [float(m["plan_ms"]) for m in ok if m["plan_ms"]]
    guide_ms = [float(m["guide_ms"]) for m in ok if m["guide_ms"]]
    usd_trip = [m["usd"] for m in ok]
    tokens_trip = [m["tokens"] for m in ok]
    calls = [c for case in run["cases"] for c in case.get("calls") or []]
    by_model: dict[str, int] = {}
    for c in calls:
        by_model[c.get("model") or "unknown"] = by_model.get(c.get("model") or "unknown", 0) + 1
    good = sum(1 for m in per if passes(m))
    fx = run.get("usd_inr")
    return {
        "provider": run.get("provider"), "ran_at": run.get("ran_at"), "golden_version": run.get("golden_version"),
        "cases": n, "unmeasured": unmeasured, "passing": _rate(good, n),
        "passing_if_names_ok": _rate(sum(1 for m in per if passes({**m, "unverified": []})), n),
        "valid": _rate(len(ok), n),
        "repaired": _rate(sum(1 for m in per if m["repaired"]), n),
        "pin_rate": _rate(pinned, mappable),
        "unverified_rate": _rate(unverified, mappable),
        "nested_plans": _rate(sum(1 for m in ok if m["nested"]), len(ok)),
        "folded": sum(m["folded"] for m in ok),
        "feasible": _rate(sum(1 for m in ok if m["feasible"]), len(ok)),
        "within_budget": _rate(sum(1 for m in budgeted if m["within_budget"]), len(budgeted)),
        "over_budget_median_pct": _q([m["over_pct"] for m in budgeted if m["over_pct"] > 0], 0.5),
        "too_small_budget_flagged": _rate(sum(1 for m in traps if m["flagged_over"]), len(traps)),
        "plan_p50_s": _s(_q(plan_ms, 0.5)), "plan_p95_s": _s(_q(plan_ms, 0.95)),
        "guide_p50_s": _s(_q(guide_ms, 0.5)), "guide_p95_s": _s(_q(guide_ms, 0.95)),
        "tokens_per_trip": round(statistics.mean(tokens_trip)) if tokens_trip else None,
        "usd_per_trip": round(statistics.mean(usd_trip), 5) if usd_trip else None,
        "inr_per_trip": round(statistics.mean(usd_trip) * fx, 3) if usd_trip and fx else None,
        "usd_inr": fx, "calls_by_model": dict(sorted(by_model.items(), key=lambda kv: -kv[1])),
        "failures": [{"id": m["id"], "why": _why(m)} for m in per if not passes(m)][:12],
        "per_case": per,
    }  # fmt: skip


def _s(ms: float | None) -> float | None:
    return round(ms / 1000, 1) if ms is not None else None


def _why(m: dict[str, Any]) -> str:
    if not m["valid"]:
        return f"no valid plan ({m['error'] or 'missing days'})"
    out = []
    if m["mappable"] and m["pinned"] / m["mappable"] < 0.8:
        out.append(f"{m['pinned']}/{m['mappable']} places pinned")
    if m["unverified"]:
        out.append("couldn't confirm on the map or Wikidata: " + ", ".join(m["unverified"][:3]))
    if m["nested"]:
        out.append("one visit twice: " + "; ".join(f"{a} / {b}" for _, a, b in m["nested"][:2]))
    if m["problems"]:
        out.append("; ".join(m["problems"][:2]))
    if m["trap_over"] and not m["flagged_over"]:
        out.append("an impossible budget wasn't flagged")
    elif m["within_budget"] is False:
        out.append(f"estimate {m['over_pct']}% over budget")
    return " · ".join(out) or "?"


def latest_runs() -> dict[str, dict[str, Any]]:
    """The newest recorded run per provider (file names are <provider>-<YYYY-MM-DD>[-n].json)."""
    out: dict[str, dict[str, Any]] = {}
    for f in sorted(RUNS.glob("*.json")):
        run = json.loads(f.read_text(encoding="utf-8"))
        out[run.get("provider", f.stem.split("-")[0])] = {**run, "file": f.name}
    return out
