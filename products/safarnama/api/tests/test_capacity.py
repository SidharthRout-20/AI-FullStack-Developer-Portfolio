"""The shared AI capacity check: a burst gets a clear wait instead of plans failing halfway."""

from __future__ import annotations

import pytest

from appcore.docstore import DocStore
from safarnama.capacity import Busy, Capacity
from safarnama.main import create_app
from tests.conftest import FakeTools, ScriptedLLM


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def store(tmp_path) -> DocStore:
    return DocStore(tmp_path / "tripweaver.sqlite3")


def test_site_wide_minute_limit_says_how_long_to_wait(store):
    clock = Clock()
    cap = Capacity(store, per_minute={"plan": 2}, clock=clock)
    cap.take("plan", "a" * 64)
    clock.now += 10
    cap.take("plan", "b" * 64)
    clock.now += 5
    with pytest.raises(Busy) as busy:
        cap.take("plan", "c" * 64)
    assert busy.value.retry_after == 46  # the first start leaves the window 45 s from now (+1 s to be safe)
    assert "46 seconds" in str(busy.value)
    clock.now += 46
    cap.take("plan", "c" * 64)  # a slot freed up


def test_kinds_are_counted_apart(store):
    cap = Capacity(store, per_minute={"plan": 1, "guide": 1}, clock=Clock())
    cap.take("plan", "a")
    cap.take("guide", "a")  # a guide doesn't use a plan's slot
    with pytest.raises(Busy):
        cap.take("plan", "b")


def test_one_traveller_cant_use_everyones_share(store):
    clock = Clock()
    cap = Capacity(store, per_minute={"plan": 100}, per_person_day=3, clock=clock)
    for _ in range(3):
        cap.take("plan", "me" * 20)
        clock.now += 120
    with pytest.raises(Busy) as busy:
        cap.take("plan", "me" * 20)
    assert "tomorrow" in str(busy.value)
    cap.take("plan", "you" * 20)  # someone else still can
    clock.now += 86_400
    cap.take("plan", "me" * 20)  # and the next day so can I


def test_only_a_short_hash_is_kept_never_the_prompt(store):
    Capacity(store, clock=Clock()).take("plan", "f" * 64)
    (entry,) = store.list("ai_capacity", parent="plan")
    assert set(entry) - {"id", "created_at", "updated_at"} == {"t", "who"}
    assert entry["who"] == "f" * 16


def test_an_unreadable_store_lets_the_request_through():
    class Broken:
        def list(self, *a, **k):
            raise RuntimeError("database down")

    Capacity(Broken(), clock=Clock()).take("plan", "a")  # type: ignore[arg-type]  # no exception


def test_plan_endpoint_answers_429_with_retry_after(settings):
    app = create_app(settings, llm_factory=lambda _: ScriptedLLM(), tools=FakeTools())
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        trips = app.state.trips
        trips.capacity = Capacity(trips.db, per_minute={"plan": 1})
        owner = c.post("/api/trips/owner").json()["token"]
        h = {"X-Trip-Owner": owner}
        assert c.post("/api/trips/plan", json={"prompt": "2 days in Lisbon in May"}, headers=h).status_code == 200
        r = c.post("/api/trips/plan", json={"prompt": "2 days in Lisbon in May"}, headers=h)
        assert r.status_code == 429
        assert 1 <= int(r.headers["Retry-After"]) <= 61
        assert "free AI tier" in r.json()["detail"]


def test_reading_a_made_guide_costs_no_capacity(settings):
    app = create_app(settings, llm_factory=lambda _: ScriptedLLM(), tools=FakeTools())
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        trips = app.state.trips
        owner = c.post("/api/trips/owner").json()["token"]
        h = {"X-Trip-Owner": owner}
        c.post("/api/trips/plan", json={"prompt": "2 days in Lisbon in May"}, headers=h)
        (trip,) = c.get("/api/trips", headers=h).json()
        trips.db.patch("trips", trip["id"], {"guide": {"origin": None, "stays": []}})
        trips.capacity = Capacity(trips.db, per_minute={"guide": 0})  # any model call would be refused
        r = c.post(f"/api/trips/{trip['id']}/guide", json={}, headers=h)
        assert r.status_code == 200  # the kept guide came back without asking the model


def test_paid_model_and_env_raise_the_per_minute_limit(tmp_path, monkeypatch):
    from appcore.docstore import DocStore
    from safarnama.capacity import Busy, Capacity

    paid = {"on": True}
    cap = Capacity(DocStore(tmp_path / "cap.sqlite3", None), clock=lambda: 1000.0, relaxed=lambda: paid["on"])
    for i in range(10):  # the free tier would stop at 3
        cap.take("plan", f"person-{i}")
    paid["on"] = False
    with pytest.raises(Busy):
        cap.take("plan", "someone-else")
    monkeypatch.setenv("SAFARNAAMA_PLANS_PER_MINUTE", "40")
    roomy = Capacity(DocStore(tmp_path / "cap2.sqlite3", None), clock=lambda: 1000.0)
    for i in range(12):
        roomy.take("plan", f"p{i}")


def test_a_broken_paid_check_falls_back_to_the_free_limits(tmp_path):
    from appcore.docstore import DocStore
    from safarnama.capacity import Busy, Capacity

    def boom():
        raise RuntimeError("db down")

    cap = Capacity(DocStore(tmp_path / "cap.sqlite3", None), clock=lambda: 1000.0, relaxed=boom)
    for i in range(3):
        cap.take("plan", f"p{i}")
    with pytest.raises(Busy):
        cap.take("plan", "p9")


def test_the_busy_message_only_mentions_a_free_tier_when_it_is_one(tmp_path):
    from appcore.docstore import DocStore
    from safarnama.capacity import Busy, Capacity

    paid = Capacity(DocStore(tmp_path / "p.sqlite3", None), per_minute={"plan": 1}, clock=lambda: 1000.0,
                    relaxed=lambda: True, paid_per_minute={"plan": 1})  # fmt: skip
    paid.take("plan", "a")
    with pytest.raises(Busy) as busy:
        paid.take("plan", "b")
    assert "free" not in str(busy.value)
    free = Capacity(DocStore(tmp_path / "f.sqlite3", None), per_minute={"plan": 1}, clock=lambda: 1000.0)
    free.take("plan", "a")
    with pytest.raises(Busy) as busy:
        free.take("plan", "b")
    assert "free AI tier" in str(busy.value)
