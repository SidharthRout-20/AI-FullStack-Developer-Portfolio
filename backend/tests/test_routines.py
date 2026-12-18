"""Tara's daily check-ins (dinner → walk nudge, steps), the Siri endpoint, steps from the phone and Web Push."""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.keeper import notify, routines, webpush
from app.keeper.routines import Intent, RoutineSettings
from app.main import create_app

DAY = dt.date(2030, 5, 1)
S = RoutineSettings()


def at(hhmm: str) -> dt.datetime:
    return routines._at(DAY, hhmm)


def keys(state, hhmm):
    return [p.key for p in routines.due(S, state, at(hhmm))]


# ── pure logic ──────────────────────────────────────────────────────────────
def test_dinner_is_asked_at_its_time_then_rechecked_at_most_twice():
    state: dict = {}
    assert keys(state, "19:40") == []
    [p] = routines.due(S, state, at("19:45"))
    assert p.key == "dinner" and p.buttons == ("done", "later", "skip")
    routines.mark_sent(state, p, at("19:45"))
    assert keys(state, "20:00") == []  # waits recheck_min (30) before asking again
    [again] = routines.due(S, state, at("20:15"))
    assert "again" in again.title
    routines.mark_sent(state, again, at("20:15"))
    assert keys(state, "21:30") == []  # max_asks reached
    assert keys({}, "23:00") == []  # more than 3 hours late: dropped, not sent


def test_had_dinner_schedules_one_walk_nudge_with_the_step_count():
    state: dict = {}
    routines.record_steps(state, 6200, at("19:00"))
    reply = routines.apply(Intent("meal_done", "dinner"), S, state, at("20:05"))
    assert "20:20" in reply
    assert keys(state, "20:10") == []
    [walk] = routines.due(S, state, at("20:20"))
    assert walk.key == "walk:dinner" and "6,200 steps so far, 3,800 to go" in walk.text
    routines.mark_sent(state, walk, at("20:20"))
    assert "walk:dinner" not in keys(state, "20:25")


def test_steps_nudge_once_in_the_evening_only_when_below_goal():
    state = routines.record_steps({}, 4000, at("18:00"))
    assert "steps" in keys(state, "20:30")
    routines.mark_sent(state, routines.due(S, state, at("20:30"))[-1], at("20:30"))
    assert "steps" not in keys(state, "20:40")
    assert "steps" not in keys(routines.record_steps({}, 11000, at("18:00")), "20:30")
    assert "steps" not in keys({}, "20:30")  # no count from the phone today: nothing to say


@pytest.mark.parametrize(
    ("text", "kind", "meal"),
    [
        ("I had dinner", "meal_done", "dinner"),
        ("done with lunch", "meal_done", "lunch"),
        ("Dinner is done", "meal_done", "dinner"),
        ("skipping dinner tonight", "meal_skip", "dinner"),
        ("I walked", "walked", None),
        ("went for a walk", "walked", None),
        ("how many steps today?", "steps_ask", None),
    ],
)
def test_check_in_replies_are_understood(text, kind, meal):
    i = routines.understand(text, {}, at("20:00"))
    assert i is not None and i.kind == kind and i.meal == meal


def test_not_yet_only_means_something_after_tara_asked():
    assert routines.understand("not yet", {}, at("20:00")) is None
    state: dict = {}
    routines.mark_sent(state, routines.due(S, state, at("19:45"))[0], at("19:45"))
    assert routines.understand("not yet", state, at("19:50")) == Intent("meal_later", "dinner")
    assert routines.understand("I'm at 6,500 steps", state, at("19:50")) == Intent("steps_set", steps=6500)
    assert routines.understand("what's the weather?", state, at("19:50")) is None


def test_web_push_payload_and_device_list():
    p = webpush.payload("Had dinner yet?", "…", links=[("Had it", "https://x/a"), ("Not yet", "https://x/b")])
    assert [a["title"] for a in p["actions"]] == ["Had it", "Not yet"] and p["links"]["a1"] == "https://x/b"
    sub = webpush.Subscription(
        endpoint="https://push.example.com/abc123456789", keys={"p256dh": "k" * 40, "auth": "a" * 16}
    )
    subs = webpush.add(webpush.add([], sub), sub)
    assert len(subs) == 1 and webpush.load(webpush.dump(subs))[0].endpoint == sub.endpoint
    assert webpush.load("not json") == []


# ── API ─────────────────────────────────────────────────────────────────────
@pytest.fixture
def owner(settings, service_factory, monkeypatch):
    sent: list[dict] = []

    async def fake_ntfy(_client, server, topic, title, message, *, urgent=False, actions=None):
        sent.append({"title": title, "message": message, "actions": actions or []})

    monkeypatch.setattr(notify, "send_ntfy", fake_ntfy)
    s = settings.model_copy(update={"cron_secret": SecretStr("tick-secret"), "background_jobs": False,
                                    "tara_owner_key": SecretStr("owner-key")})  # fmt: skip
    with TestClient(create_app(s, service_factory=service_factory)) as c:
        c.headers["X-Tara-Owner-Key"] = "owner-key"
        c.sent = sent  # type: ignore[attr-defined]
        yield c


def test_siri_handles_check_ins_steps_and_goodbye(owner):
    out = owner.post("/api/keeper/siri", json={"text": "I had dinner", "steps": 7000}).json()
    assert out["listen"] is True and "brisk walk" in out["speak"]
    assert "3,000 to go" in owner.post("/api/keeper/siri", json={"text": "how many steps so far"}).json()["speak"]
    bye = owner.post("/api/keeper/siri", json={"text": "thanks, that's all"}).json()
    assert bye == {
        "speak": "Okay. I'm here when you need me.",
        "listen": False,
        "open_url": "",
        "timer_minutes": 0,
        "then": "stop",
    }
    assert owner.post("/api/keeper/siri", json={"text": ""}).json()["listen"] is True


def test_siri_and_steps_are_the_owners_only(owner):
    stranger = {"X-Tara-Owner-Key": "", "X-Visitor": "v" * 20}
    assert owner.post("/api/keeper/siri", json={"text": "hi"}, headers=stranger).status_code == 403
    assert owner.post("/api/keeper/health/steps", json={"steps": 10}, headers=stranger).status_code == 403
    out = owner.post("/api/keeper/health/steps", json={"steps": 9500}).json()
    assert out["goal"] == 10000 and "500 to go" in out["message"]


def test_the_cron_sends_the_dinner_check_in_with_one_tap_replies(owner):
    local = dt.datetime.now(dt.UTC).replace(tzinfo=None) + dt.timedelta(hours=5, minutes=30)
    check = (local - dt.timedelta(minutes=1)).strftime("%H:%M")
    owner.get("/api/keeper/agenda", headers={"X-TZ-Offset": "-330"})  # Tara learns the phone's timezone
    assert owner.put("/api/keeper/reminders/settings", json={"ntfy_topic": "keeper-test-123", "quiet_enabled": False,
                                                             "brief_push": False}).status_code == 200  # fmt: skip
    assert owner.put("/api/keeper/routines", json={"dinner_check": check, "step_check": "00:00"}).status_code == 200
    out = owner.get("/api/cron/tick", headers={"Authorization": "Bearer tick-secret"}).json()
    assert out["keeper"]["checkins_sent"] == 1
    [msg] = owner.sent
    assert msg["title"] == "Had dinner yet?" and [a["label"] for a in msg["actions"]] == [
        "Had it",
        "Not yet",
        "Skip today",
    ]
    assert owner.get("/api/cron/tick?key=tick-secret").json()["keeper"]["checkins_sent"] == 0  # not again so soon

    had_it = msg["actions"][0]["url"].replace("http://testserver", "")
    r = owner.post(had_it)
    assert r.status_code == 200 and "dinner done" in r.json()["message"]
    assert owner.post(had_it.replace("t=", "t=x")).status_code == 410
    today = owner.get("/api/keeper/today/checkins", headers={"X-TZ-Offset": "-330"}).json()
    assert today["state"]["meals"]["dinner"]["status"] == "done"


def test_the_app_understands_check_in_replies_too(owner):
    out = owner.post("/api/keeper/command", json={"text": "done with dinner"}).json()
    assert out["action"] == "checkin" and "brisk walk" in out["reply"]


def test_push_needs_server_keys(owner):
    assert owner.get("/api/keeper/push/key").json() == {"key": None, "devices": 0}
    sub = {"endpoint": "https://push.example.com/abc123456789", "keys": {"p256dh": "k" * 40, "auth": "a" * 16}}
    assert owner.post("/api/keeper/push/subscribe", json=sub).status_code == 503
