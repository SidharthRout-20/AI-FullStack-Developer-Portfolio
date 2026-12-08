"""Live traffic: every model call's metadata goes to the database (never prompts or answers), and the Quality page
reads per-product numbers from it. Eval runs are kept apart. Fully mocked: no model or network calls."""

from __future__ import annotations

import asyncio
import datetime as dt
import json

import pytest

from app.traffic import SOURCE, Traffic, summary
from appcore.docstore import DocStore
from appcore.llm import NoCompatibleModelError, set_call_sink
from appcore.llm.transport import ProviderError
from tests.test_llm_router import make, req


@pytest.fixture
def log(tmp_path):
    traffic = Traffic(DocStore(tmp_path / "evals.sqlite3"))
    set_call_sink(traffic.record)
    yield traffic
    set_call_sink(None)


def test_every_model_call_is_logged_with_metadata_only(settings, log):
    r, _, _ = make(settings)
    secret = "my passport is in the blue suitcase"
    asyncio.run(r.execute_request(req("keeper.chat", secret)))
    r2, _, _ = make(settings, script={"openai/gpt-oss-120b": [ProviderError("rate_limit", retry_after=60.0)]})
    with pytest.raises(NoCompatibleModelError):
        asyncio.run(r2.execute_request(req("efi.investigate", "Traceback: secret")))
    rows = log.rows(days=1)
    assert len(rows) == 2 and "suitcase" not in str(rows) and "Traceback" not in str(rows)
    ok = next(x for x in rows if x["product"] == "tara")
    assert ok["outcome"] == "ok" and ok["task"] == "keeper.chat" and ok["latency_ms"] is not None
    assert ok["input_tokens"] == 50 and ok["source"] == "live"
    refused = next(x for x in rows if x["product"] == "jasoos")
    assert refused["outcome"] == "no_compatible_model" and refused["error"] == "quota"


def test_eval_calls_are_kept_apart_from_live_traffic(settings, log):
    r, _, _ = make(settings)
    token = SOURCE.set("eval")
    try:
        asyncio.run(r.execute_request(req("keeper.command")))
    finally:
        SOURCE.reset(token)
    assert log.rows(days=1) == [] and len(log.rows(days=1, source="eval")) == 1


def test_the_quality_page_numbers_per_product_and_feature():
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    rows = [
        {"at": now, "product": "tara", "task": "keeper.chat", "outcome": "ok", "latency_ms": ms, "fallback": fb,
         "input_tokens": 40, "output_tokens": 10}
        for ms, fb in ((400, False), (600, False), (800, True), (1000, False))
    ] + [{"at": now, "product": "tara", "task": "keeper.chat", "outcome": "no_compatible_model", "error": "quota"}]  # fmt: skip
    s = summary(rows)
    tara = s["products"][0]
    assert tara["name"] == "Tara" and tara["calls"] == 5 and tara["ok"] == 4 and tara["success_rate"] == 0.8
    assert tara["refused_free_tier"] == 1 and tara["fallback_rate"] == 0.2 and tara["p50_ms"] == 700
    assert tara["features"][0]["task"] == "keeper.chat" and tara["avg_tokens"] == 50
    assert s["per_day"][0]["calls"] == 5 and len(s["recent"]) == 5


def test_old_rows_are_pruned(tmp_path):
    traffic = Traffic(DocStore(tmp_path / "evals.sqlite3"))
    traffic.record({"at": "2020-01-01T00:00:00+00:00", "product": "keeper", "feature": "chat", "outcome": "ok"})
    with traffic.store.db.tx() as c:  # backdate the row as if it was written then
        c.execute("UPDATE {docs} SET updated_at = ?", ("2020-01-01T00:00:00+00:00",))
    assert traffic.prune() == 1 and traffic.store.list("calls") == []


def test_the_traffic_endpoint_is_public_and_holds_no_content(client):
    client.app.state.traffic.record({"at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                                     "product": "codelens", "feature": "ask", "model": "m", "outcome": "ok",
                                     "latency_ms": 900})  # fmt: skip
    body = client.get("/api/evals/traffic?days=7").json()
    assert body["days"] == 7 and body["total"]["calls"] == 1 and body["products"][0]["name"] == "CodeLens"
    assert set(body["recent"][0]) == {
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
    }  # never the trip, the prompt or the answer
    assert client.get("/api/evals/traffic?days=400").status_code == 422


def test_cost_per_trip_adds_up_every_call_for_one_trip(client):
    """understand + plan + guide for one trip, priced at list price; the trip's id never leaves the server."""
    t = client.app.state.traffic
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    for feature, model, i, o in (("understand", "openai/gpt-oss-20b", 600, 150), ("plan", "openai/gpt-oss-120b", 900, 1300),
                                 ("guide", "claude-haiku-5-5", 2500, 1800)):  # fmt: skip
        t.record({"at": now, "product": "tripweaver", "feature": feature, "model": model, "outcome": "ok",
                  "latency_ms": 1000, "input_tokens": i, "output_tokens": o, "trip": "trip123abc"})  # fmt: skip
    t.record({"at": now, "product": "tripweaver", "feature": "companion", "model": "claude-haiku-5-5", "outcome": "ok",
              "latency_ms": 500, "input_tokens": 100, "output_tokens": 100, "trip": "no-plan-in-window"})  # fmt: skip
    body = client.get("/api/evals/traffic?days=7").json()
    cost = body["per_trip"]
    want = (600 * 0.17 + 150 * 0.36 + 900 * 0.33 + 1300 * 0.71 + 2500 * 0.10 + 1800 * 0.50) / 1e6
    assert cost["trips"] == 1 and cost["usd_mean"] == pytest.approx(want, abs=1e-5)
    assert cost["providers"] == {"groq": 2, "anthropic": 1}
    assert "trip123abc" not in json.dumps(body)
