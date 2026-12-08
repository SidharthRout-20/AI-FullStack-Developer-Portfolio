"""Owner-run live evaluation: plans every golden trip with a real model and real map services, records the result.

    python -m safarnama.evals --provider groq            # the site's Groq router (free tier: paced, ~1 trip/minute)
    python -m safarnama.evals --provider anthropic       # Claude Haiku 5.5, effort low (needs ANTHROPIC_API_KEY)
    python -m safarnama.evals --provider groq --only munnar-nested,delhi-1day --no-guide
    python -m safarnama.evals --score runs/groq-2026-12-08.json   # just print the summary of a recorded run
    python -m safarnama.evals --judge runs/groq-2026-12-08.json   # optional: Claude Sonnet 5.5 reads 10 plans

Spends the owner's money or free-tier quota, so it never runs in CI or from the public Quality page: those only score
the recorded runs (score.py). Keys come from the environment or the repo's .env; they are never printed or recorded.
What a run keeps: the plan as the traveller sees it, the cost estimate, timings and each model call's metadata. Never
the model's raw replies, the prompts it was sent, or anything about the person running it.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import logging
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from safarnama.evals.score import RUNS, golden, summarise

# The repository root, for its .env: the nearest folder above with a .git (this repository on its own, or the
# portfolio monorepo that also carries it). Never a folder outside the repository.
HERE = Path(__file__).resolve()
ROOT = next((p for p in HERE.parents if (p / ".git").exists()), HERE.parents[4])
# Wikimedia asks API clients to say what they are (its robot policy refuses bare names); no personal details.
UA = {
    "User-Agent": "SafarnaamaEval/1.0 (https://www.mediawiki.org/wiki/API:Etiquette; travel itinerary quality check) httpx"
}
log = logging.getLogger("safarnama.evals")


class Recorder(logging.Handler):
    """Counts JSON repairs from appcore's structured-output log lines (what happened, not what was said)."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.salvaged = self.retried = 0

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if "kept the complete part" in msg:
            self.salvaged += 1
        elif "Structured output attempt" in msg:
            self.retried += 1


class MeteredClaude:
    """Claude through appcore's ClaudeLLM, bound per task, reporting each call like the backend's paid switch does."""

    def __init__(self, inner: Any, task: str = "app.unspecified") -> None:
        self.inner, self.task = inner, task

    def for_task(self, task: str) -> MeteredClaude:
        return MeteredClaude(self.inner, task)

    async def complete(self, system: str | None, messages: Any, *, short: bool = False) -> str:
        from appcore.llm.router import report_call

        t0 = time.perf_counter()
        outcome = "error"
        try:
            text = await self.inner.complete(system, messages, short=short)
            outcome = "ok"
            return text
        finally:
            u = getattr(self.inner, "last_usage", None)
            product, _, feature = self.task.partition(".")
            report_call({"product": product, "feature": feature, "model": self.inner._s.claude_model,
                         "outcome": outcome, "latency_ms": round((time.perf_counter() - t0) * 1000),
                         "input_tokens": getattr(u, "input_tokens", 0) if u else 0,
                         "output_tokens": getattr(u, "output_tokens", 0) if u else 0, "fallback": False})  # fmt: skip

    async def stream(self, system: str | None, messages: Any):  # pragma: no cover - not used by planning
        yield await self.complete(system, messages)


def _settings(provider: str, data_dir: Path) -> Any:
    from safarnama.settings import API_DIR, SafarnamaSettings

    env = tuple(p for p in (ROOT / ".env", API_DIR / ".env") if p.exists())
    over: dict[str, Any] = {"data_dir": data_dir, "database_url": None, "environment": "development",
                            "llm_provider": provider}  # fmt: skip
    if provider == "anthropic":
        over |= {"claude_model": "claude-haiku-5-5", "claude_effort": "low"}
    return SafarnamaSettings(_env_file=env, **over)


def _llm(settings: Any) -> Any:
    from appcore.llm.chat import ClaudeLLM, build_llm

    return MeteredClaude(ClaudeLLM(settings)) if settings.llm_provider == "anthropic" else build_llm(settings)


def _origin(prompt: str) -> str | None:
    m = re.search(r"\bfrom ([A-Z][a-zA-Z]+(?: [A-Z][a-zA-Z]+)?)", prompt)
    return m.group(1) if m else None


def _singular(text: str) -> str:
    return " ".join(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in text.split())


async def _wd_get(client: httpx.AsyncClient, **params: str) -> dict[str, Any] | None:
    for attempt in range(2):
        try:
            r = await client.get("https://www.wikidata.org/w/api.php", params={**params, "format": "json"}, headers=UA,
                                 timeout=10)  # fmt: skip
            if r.status_code == 200:
                return r.json()
        except (httpx.HTTPError, ValueError):
            pass
        await asyncio.sleep(3 * (attempt + 1))
    return None


async def _in_country(client: httpx.AsyncClient, ids: list[str], country: str) -> bool:
    """Whether any of these Wikidata items has `country` as its country (P17): for items whose one-line description
    doesn't say where they are ("fort built by Rani Chennabhairadevi")."""
    from safarnama.service import same_country

    got = await _wd_get(client, action="wbgetentities", ids="|".join(ids[:5]), props="claims")
    qids = {
        c["mainsnak"]["datavalue"]["value"]["id"]
        for e in ((got or {}).get("entities") or {}).values()
        for c in (e.get("claims") or {}).get("P17", [])
        if (c.get("mainsnak") or {}).get("datavalue")
    }
    if not qids:
        return False
    labels = await _wd_get(client, action="wbgetentities", ids="|".join(sorted(qids)[:5]), props="labels",
                           languages="en")  # fmt: skip
    return any(
        same_country(country, ((e.get("labels") or {}).get("en") or {}).get("value"))
        for e in ((labels or {}).get("entities") or {}).values()
    )


async def _on_wikidata(client: httpx.AsyncClient, name: str, place: str, country: str = "") -> bool | None:
    """A stop the map couldn't find: is it a real, known place (on Wikidata, described as being there)? Matches the
    label or the alias the search matched ("Golden Temple" is an alias of Harmandir Sahib), singular or plural
    ("Dilwara Temples"), and located by its description or, failing that, its country (P17). None when Wikidata
    didn't answer (after one retry): unknown, not "not found"."""
    from safarnama import stops

    found = await _wd_get(
        client, action="wbsearchentities", search=stops.bare_name(name)[:80], language="en", limit="7"
    )
    if found is None:
        return None
    hits = found.get("search") or []
    want = _singular(stops.core_name(stops.bare_name(name)))
    words = {w for w in re.findall(r"[a-z]+", place.lower()) if len(w) > 3}
    named = []
    for h in hits:
        names = {h.get("label") or "", (h.get("match") or {}).get("text") or "", *(h.get("aliases") or [])}
        if not any(n and stops.same_place(want, _singular(stops.core_name(n))) for n in names):
            continue
        if not words or words & set(re.findall(r"[a-z]+", (h.get("description") or "").lower())):
            return True
        named.append(h["id"])
    return bool(named and country) and await _in_country(client, named, country)


def _slim(trip: dict[str, Any]) -> dict[str, Any]:
    keep = ("name", "place_query", "kind", "time", "duration_min", "lat", "lng", "bbox", "placeless", "added",
            "includes", "verified", "pinned")  # fmt: skip
    return {
        "title": trip.get("title"), "city": {k: trip.get("city", {}).get(k) for k in ("name", "country", "lat", "lng")},
        "destinations": [{k: d.get(k) for k in ("name", "country", "start_day", "end_day")} for d in trip.get("destinations") or []],
        "party": trip.get("party"), "budget": trip.get("budget"), "stay_level": trip.get("stay_level"),
        "folded": trip.get("folded") or [],
        "days": [{"day": d["day"], "date": d.get("date"), "weather": d.get("weather"),
                  "issues": [i.get("type") for i in d.get("issues") or []],
                  "route": {"drive_min": (d.get("route") or {}).get("drive_min"),
                            "legs": [{k: leg.get(k) for k in ("minutes", "peak_minutes", "km")} for leg in (d.get("route") or {}).get("legs") or []]},
                  "activities": [{k: a.get(k) for k in keep if a.get(k) is not None} for a in d["activities"]]}
                 for d in trip.get("days") or []],
    }  # fmt: skip


async def run_case(svc: Any, case: dict[str, Any], calls: list[dict[str, Any]], rec: Recorder, guide: bool,
                   client: httpx.AsyncClient, pause: float = 0) -> dict[str, Any]:  # fmt: skip
    from safarnama import guide as guide_mod

    calls.clear()
    rec.salvaged = rec.retried = 0
    ch = case.get("choices") or {}
    out: dict[str, Any] = {k: case.get(k) for k in ("id", "prompt", "choices", "tags", "expect")}
    t0 = time.perf_counter()
    trip = None
    try:
        async for ev in svc.plan(case["prompt"], dt.date.today(), "eval-owner", party=ch.get("party"),
                                 travellers=ch.get("travellers"), budget=ch.get("budget"),
                                 currency=ch.get("currency"), stay_level=ch.get("stay_level")):  # fmt: skip
            if ev.get("event") == "step" and ev.get("step") == "understand":
                m = re.search(r"(\d+) days in", ev.get("detail", ""))
                out["days_requested"] = int(m.group(1)) if m else None
            if ev.get("event") == "done":
                trip = ev["trip"]
        out["ok"], out["error"] = trip is not None, None if trip else "no trip"
    except Exception as exc:  # noqa: BLE001 - a failed plan is a result, not a crash
        out["ok"], out["error"] = False, f"{type(exc).__name__}: {str(getattr(exc, 'detail', exc))[:160]}"
    out["plan_ms"] = round((time.perf_counter() - t0) * 1000)
    if trip:
        place = f"{trip['city'].get('name', '')} {trip['city'].get('country', '')}"
        for d in trip["days"]:
            for a in d["activities"]:
                if (
                    a.get("lat") is None
                    and not a.get("placeless")
                    and a.get("kind") != "transit"
                    and not a.get("added")
                ):
                    a["verified"] = await _on_wikidata(
                        client, a["name"], place, (trip.get("city") or {}).get("country") or ""
                    )
        if guide:
            if pause:
                await asyncio.sleep(pause)  # a fresh tokens-a-minute budget, so the guide gets the model it's routed to
            t1 = time.perf_counter()
            try:
                g = await svc.guide(svc.db.get("trips", trip["id"]), _origin(case["prompt"]))
                trip = svc.db.get("trips", trip["id"])
                est = guide_mod.estimates(trip) or {}
                chosen = (est.get("levels") or {}).get(est.get("chosen")) or {}
                lo, hi = (
                    (chosen.get("total") or [None, None])[:2] if isinstance(chosen.get("total"), list) else (None, None)
                )
                out["estimate"] = {"tier": est.get("chosen"), "lo": lo, "hi": hi, "status": chosen.get("status"),
                                   "budget": (trip.get("budget") or {}).get("total"),
                                   "currency": (trip.get("budget") or {}).get("currency"),
                                   "getting_there": bool(g.get("getting_there"))}  # fmt: skip
                out["guide_ok"] = True
            except Exception as exc:  # noqa: BLE001
                out["guide_ok"], out["guide_error"] = False, f"{type(exc).__name__}: {str(exc)[:160]}"
            out["guide_ms"] = round((time.perf_counter() - t1) * 1000)
        out["trip"] = _slim(trip)
    out["calls"] = [dict(c) for c in calls]
    out["repairs"] = {"salvaged": rec.salvaged, "retried": rec.retried}
    return out


async def main(args: argparse.Namespace) -> int:
    from appcore.docstore import DocStore
    from appcore.llm import set_call_sink
    from safarnama.service import Tools, TripService

    cases = golden()
    chosen = [c for c in cases["cases"] if not args.only or c["id"] in args.only.split(",")]
    data_dir = Path(args.cache or (Path(tempfile.gettempdir()) / "safarnaama-eval"))
    data_dir.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - a one-off CLI, before any request
    settings = _settings(args.provider, data_dir)
    if args.provider == "anthropic" and not (
        settings.anthropic_api_key and settings.anthropic_api_key.get_secret_value()
    ):
        print("ANTHROPIC_API_KEY isn't set (environment or .env). Nothing was run.", file=sys.stderr)
        return 2
    llm = _llm(settings)
    svc = TripService(DocStore(data_dir / "evaltrips.sqlite3", None), lambda: llm, Tools())
    calls: list[dict[str, Any]] = []
    set_call_sink(lambda c: calls.append({k: c.get(k) for k in ("product", "feature", "model", "outcome", "fallback",
                                                                "latency_ms", "input_tokens", "output_tokens")}
                                         | {"task": f"{c.get('product')}.{c.get('feature')}"}))  # fmt: skip
    rec = Recorder()
    logging.getLogger("appcore.llm.structured").addHandler(rec)
    logging.getLogger("appcore.llm.structured").setLevel(logging.INFO)
    async with httpx.AsyncClient() as client:
        try:
            fx = (await svc.tools.fx("USD", "INR") or {}).get("rate")
        except Exception:  # noqa: BLE001
            fx = None
        results = []
        for i, case in enumerate(chosen):
            r = await run_case(svc, case, calls, rec, not args.no_guide, client, 61 if args.pace_tpm else 0)
            results.append(r)
            tok = sum((c.get("input_tokens") or 0) + (c.get("output_tokens") or 0) for c in r["calls"])
            print(f"[{i + 1}/{len(chosen)}] {case['id']}: {'ok' if r['ok'] else 'FAILED ' + str(r['error'])} · "
                  f"{r['plan_ms'] / 1000:.0f}s plan, {r.get('guide_ms', 0) / 1000:.0f}s guide · {tok} tokens", flush=True)  # fmt: skip
            if args.pace_tpm and i + 1 < len(chosen):
                await asyncio.sleep(61)  # stay under the tokens-a-minute limit: each trip starts on a fresh minute
    run = {"provider": args.provider, "ran_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
           "golden_version": cases["version"], "guide": not args.no_guide, "usd_inr": fx,
           "settings": {"model": settings.claude_model if args.provider == "anthropic" else "groq router",
                        "effort": settings.claude_effort if args.provider == "anthropic" else None},
           "cases": results}  # fmt: skip
    RUNS.mkdir(exist_ok=True)
    name = args.out or f"{args.provider}-{dt.date.today().isoformat()}.json"
    if args.into:  # re-ran a few cases (say, ones the free tier refused): replace them in an earlier run
        name = args.into.name
        old = json.loads((RUNS / name).read_text(encoding="utf-8"))  # noqa: ASYNC240 - a one-off CLI
        fresh = {c["id"]: c for c in results}
        old["cases"] = [fresh.pop(c["id"], c) for c in old["cases"]] + list(fresh.values())
        old["rerun_at"] = run["ran_at"]
        run = old
    (RUNS / name).write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: ASYNC240
    print(f"Recorded {RUNS / name}")
    _print(summarise(run))
    return 0


async def verify(path: Path) -> int:
    """Re-check a recorded run's unpinned stops on Wikidata (no model, no re-planning) and save the answers."""
    run = json.loads(path.read_text(encoding="utf-8"))  # noqa: ASYNC240 - a one-off CLI
    changed = unknown = 0
    async with httpx.AsyncClient() as client:
        for case in run["cases"]:
            trip = case.get("trip") or {}
            place = f"{(trip.get('city') or {}).get('name', '')} {(trip.get('city') or {}).get('country', '')}"
            for d in trip.get("days") or []:
                for a in d["activities"]:
                    if (
                        a.get("lat") is None
                        and not a.get("placeless")
                        and a.get("kind") != "transit"
                        and not a.get("added")
                    ):
                        now = await _on_wikidata(
                            client, a["name"], place, (trip.get("city") or {}).get("country") or ""
                        )
                        if now is None:
                            unknown += 1
                            continue  # keep the earlier answer rather than count a failed request as "not found"
                        changed += int(now != bool(a.get("verified")))
                        a["verified"] = now
                        await asyncio.sleep(0.5)  # gentle with a free public API
    path.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: ASYNC240
    print(f"Re-checked {path.name}: {changed} answers changed, {unknown} not answered by Wikidata (kept as they were)")
    _print(summarise(run))
    return 0


def _print(s: dict[str, Any]) -> None:
    show = {k: v for k, v in s.items() if k not in ("per_case",)}
    print(json.dumps(show, ensure_ascii=False, indent=1))


JUDGE = """You are an experienced local travel guide reviewing an itinerary someone else wrote. Score it 1-5 on: does it
read like advice from someone who knows the place (real neighbourhoods, sensible order, local food, timing that suits
the place)? Reply with JSON only: {"score": 1-5, "why": "one sentence"}."""


async def judge(path: Path, n: int) -> int:
    """Optional, owner-only: Claude Sonnet 5.5 reads up to n recorded plans. Costs a few cents; never in CI."""
    from pydantic import BaseModel, Field

    from appcore.ai import ask_json
    from appcore.llm.chat import ClaudeLLM

    class Verdict(BaseModel):
        score: int = Field(ge=1, le=5)
        why: str = ""

    settings = _settings("anthropic", Path(tempfile.gettempdir()))
    if not (settings.anthropic_api_key and settings.anthropic_api_key.get_secret_value()):
        print("ANTHROPIC_API_KEY isn't set. Nothing was run.", file=sys.stderr)
        return 2
    llm = ClaudeLLM(settings.model_copy(update={"claude_model": "claude-sonnet-5-5", "claude_effort": "low"}))
    run = json.loads(path.read_text(encoding="utf-8"))  # noqa: ASYNC240 - a one-off CLI
    scores = []
    for case in [c for c in run["cases"] if c.get("trip")][:n]:
        days = "\n".join(f"Day {d['day']}: " + "; ".join(f"{a.get('time')} {a['name']}" for a in d["activities"])
                         for d in case["trip"]["days"])  # fmt: skip
        v = await ask_json(lambda: llm, JUDGE, f"Request: {case['prompt']}\n\n{days}", Verdict, limit_s=60)
        scores.append(v.score)
        print(f"{case['id']}: {v.score}/5 · {v.why}")
    if scores:
        print(f"Local-guide score: mean {sum(scores) / len(scores):.2f}/5 over {len(scores)} plans")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(prog="python -m safarnama.evals", description=__doc__.split("\n\n")[0])
    p.add_argument("--provider", choices=("groq", "anthropic"))
    p.add_argument("--only", help="comma-separated case ids")
    p.add_argument("--no-guide", action="store_true", help="plans only (no guide, so no cost estimate)")
    p.add_argument("--pace-tpm", type=int, default=0, help="stay under this many tokens a minute (free tier: 8000)")
    p.add_argument("--cache", help="directory for the map lookup cache (kept between runs)")
    p.add_argument("--out", help="file name under evals/runs/")
    p.add_argument("--into", type=Path, help="merge the cases run now into this earlier run file (replacing them)")
    p.add_argument("--verify", type=Path, help="re-check a recorded run's unpinned stops on Wikidata and exit")
    p.add_argument("--score", type=Path, help="print the summary of a recorded run and exit")
    p.add_argument("--judge", type=Path, help="score up to --judge-n recorded plans with Claude Sonnet 5.5")
    p.add_argument("--judge-n", type=int, default=10)
    a = p.parse_args()
    logging.basicConfig(level=logging.WARNING)
    if a.score:
        _print(summarise(json.loads(a.score.read_text(encoding="utf-8"))))
        sys.exit(0)
    if a.verify:
        sys.exit(asyncio.run(verify(a.verify)))
    if a.judge:
        sys.exit(asyncio.run(judge(a.judge, a.judge_n)))
    if not a.provider:
        p.error("--provider is required to run live")
    sys.exit(asyncio.run(main(a)))
