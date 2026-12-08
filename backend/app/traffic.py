"""Live traffic: how each product's model calls go on real use, kept in the database (not just in server memory).

The eval suites (app/evals.py) measure quality on labelled cases when someone presses "Run". This is the other half:
one row per real model call, written by the LLM router as the call finishes (`appcore.llm.set_call_sink`), so the
Quality page can show per product and per feature how many calls there were, how many succeeded, how long they
took (p50 / p95), how often the router had to fall back to another model or the free tier ran out, and the tokens
used.

What a row holds: when, product, feature, model, provider, outcome, error kind, fallback, attempts, latency, tokens,
their list-price cost in USD, and (Safarnaama) the trip's id, so the cost of one trip can be added up. Never the prompt,
the answer, or who asked. Rows older than KEEP_DAYS are pruned (a retention policy, applied as rows are
written). Eval runs are tagged `source="eval"` so they never inflate the live numbers.

* GET /api/evals/traffic?days=7 → per product and feature: calls, success rate, latency, fallbacks, tokens; plus the
  most recent calls (metadata only).
"""

from __future__ import annotations

import contextvars
import datetime as dt
import logging
import secrets
import statistics
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, Query, Request

from appcore.docstore import DocStore
from appcore.llm.prices import provider_of, usd_of

logger = logging.getLogger(__name__)

KEEP_DAYS = 30
COLLECTION = "calls"
# Calls made while an eval suite runs are tagged "eval" (set by app.evals around each run).
SOURCE: contextvars.ContextVar[str] = contextvars.ContextVar("traffic_source", default="live")

# Task prefixes ("keeper.chat") → the product people know.
PRODUCTS = {"keeper": "tara", "tara": "tara", "tripweaver": "safarnaama", "codelens": "codelens", "efi": "jasoos",
            "documind": "portfolio", "safety": "safety"}  # fmt: skip
NAMES = {"tara": "Tara", "safarnaama": "Safarnaama", "codelens": "CodeLens", "jasoos": "Jasoos",
         "portfolio": "Ask about my work", "safety": "Safety checks", "labs": "Labs"}  # fmt: skip
FIELDS = ("at", "product", "feature", "model", "outcome", "error", "fallback", "attempts", "latency_ms",
          "input_tokens", "output_tokens", "estimated", "complexity", "trip")  # fmt: skip


class Traffic:
    """The call log. `record` is the router's sink: quick, and it never raises."""

    def __init__(self, store: DocStore) -> None:
        self.store = store
        self._writes = 0

    def record(self, call: dict[str, Any]) -> None:
        row = {k: call.get(k) for k in FIELDS} | {"source": SOURCE.get(), "provider": provider_of(call.get("model")),
                                                   "usd": round(usd_of(call), 6),
                                                   "product": PRODUCTS.get(call.get("product") or "", "labs"),
                                                   "task": f"{call.get('product')}.{call.get('feature')}"}  # fmt: skip
        try:
            self.store.append(COLLECTION, row, id=f"{row['at']}:{secrets.token_hex(4)}")
            self._writes += 1
            if self._writes % 100 == 1:  # now and then: keep only the last KEEP_DAYS
                self.prune()
        except Exception:  # noqa: BLE001 - losing one log row must never fail the user's request
            logger.info("traffic: call log write failed")

    def prune(self) -> int:
        cutoff = (dt.datetime.now(dt.UTC) - dt.timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
        return self.store.prune(COLLECTION, cutoff)

    def rows(self, days: int, source: str = "live", limit: int = 5000) -> list[dict[str, Any]]:
        since = (dt.datetime.now(dt.UTC) - dt.timedelta(days=days)).isoformat(timespec="seconds")
        return [r for r in self.store.list(COLLECTION, limit=limit) if r.get("source") == source
                and (r.get("at") or "") >= since]  # fmt: skip


def _stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """What a group of calls says: volume, success, latency of the successful ones, fallbacks, free-tier refusals."""
    n = len(rows)
    ok = [r for r in rows if r.get("outcome") == "ok"]
    times = sorted(float(r["latency_ms"]) for r in ok if r.get("latency_ms") is not None)
    q = statistics.quantiles(times, n=20) if len(times) >= 2 else times
    tokens = [(r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) for r in ok]
    return {
        "calls": n,
        "ok": len(ok),
        "success_rate": round(len(ok) / n, 3) if n else None,
        "empty": sum(1 for r in rows if r.get("outcome") == "empty"),
        "refused_free_tier": sum(1 for r in rows if r.get("error") == "quota"),
        "failed": sum(1 for r in rows if r.get("outcome") not in ("ok", "empty")),
        "fallback_rate": round(sum(1 for r in rows if r.get("fallback")) / n, 3) if n else None,
        "p50_ms": round(statistics.median(times)) if times else None,
        "p95_ms": round(q[-1]) if times else None,
        "avg_tokens": round(sum(tokens) / len(tokens)) if tokens else None,
        "tokens": sum(tokens),
        "usd": round(sum(float(r.get("usd") or 0) for r in rows), 4),
        "providers": dict(Counter(r.get("provider") or "groq" for r in rows)),
    }


def per_trip(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Safarnaama's cost per trip: every call tagged with one trip (understand, plan, guide, companion…) added up.
    Only trips whose plan was made in the window count, so a trip isn't split across two windows."""
    trips: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r.get("trip"):
            trips[r["trip"]].append(r)
    planned = {t: rs for t, rs in trips.items() if any(r.get("task") == "tripweaver.plan" for r in rs)}
    if not planned:
        return None
    usd = sorted(sum(float(r.get("usd") or 0) for r in rs) for rs in planned.values())
    tokens = sorted(sum((r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) for r in rs)
                    for rs in planned.values())  # fmt: skip
    return {"trips": len(planned), "usd_mean": round(statistics.mean(usd), 5),
            "usd_median": round(statistics.median(usd), 5),
            "usd_p95": round(usd[min(len(usd) - 1, int(len(usd) * 0.95))], 5),
            "tokens_median": round(statistics.median(tokens)),
            "calls_per_trip": round(statistics.mean(len(rs) for rs in planned.values()), 1),
            "providers": dict(Counter(r.get("provider") or "groq" for rs in planned.values() for r in rs)),
            "list_price_note": "Priced at each provider's list price; Groq's free tier bills nothing."}  # fmt: skip


def summary(rows: list[dict[str, Any]], recent: int = 25) -> dict[str, Any]:
    by_product: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_task: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_product[r.get("product") or "labs"].append(r)
        by_task[(r.get("product") or "labs", r.get("task") or "")].append(r)
        by_day[(r.get("at") or "")[:10]].append(r)
    products = [
        {"id": p, "name": NAMES.get(p, p), **_stats(rs),
         "features": sorted(({"task": t, **_stats(ts)} for (pp, t), ts in by_task.items() if pp == p),
                            key=lambda x: -x["calls"])}
        for p, rs in by_product.items()
    ]  # fmt: skip
    return {
        "total": _stats(rows),
        "products": sorted(products, key=lambda x: -x["calls"]),
        "per_trip": per_trip(rows),
        "per_day": [
            {"day": d, "calls": len(rs), "ok": sum(1 for r in rs if r.get("outcome") == "ok")}
            for d, rs in sorted(by_day.items())
        ],  # fmt: skip
        "recent": [
            {
                k: r.get(k)
                for k in (
                    "at",
                    "product",
                    "task",
                    "model",
                    "provider",
                    "outcome",
                    "error",
                    "fallback",
                    "latency_ms",
                    "usd",
                )
            }
            for r in rows[:recent]
        ],  # fmt: skip
    }


router = APIRouter(prefix="/api/evals", tags=["quality"])


@router.get("/traffic")
def traffic(request: Request, days: int = Query(7, ge=1, le=KEEP_DAYS)) -> dict[str, Any]:
    """How the products' model calls went on real use over the last `days` (metadata only, no prompts or answers)."""
    log: Traffic | None = getattr(request.app.state, "traffic", None)
    if log is None:
        return {"days": days, "kept_days": KEEP_DAYS, "total": _stats([]), "products": [], "per_day": [], "recent": []}
    return {"days": days, "kept_days": KEEP_DAYS, **summary(log.rows(days))}
