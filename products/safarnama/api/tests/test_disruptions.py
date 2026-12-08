"""Proactive disruption alerts: one test per rule, the suggested fixes, and the confirm-to-apply endpoint."""

from __future__ import annotations

import datetime as dt

from safarnama import alerts


def _a(aid, name, time, kind="outdoor", dur=90, **kw):
    return {"id": aid, "name": name, "time": time, "kind": kind, "duration_min": dur, "lat": 26.9, "lng": 75.8, **kw}


def _day(acts, **kw):
    return {"day": 1, "date": "2030-05-01", "activities": acts, **kw}


def test_rain_at_an_outdoor_stop_suggests_swapping_with_an_indoor_one():
    day = _day([_a("fort", "Amber Fort", "10:00"), _a("museum", "Albert Hall Museum", "15:00", "indoor")],
               hourly_rain=[[h, 85 if h < 13 else 10] for h in range(24)])  # fmt: skip
    (x,) = alerts.day_alerts(day)
    assert (
        x["type"] == "rain" and x["activity"] == "fort" and "85%" in x["text"] and x["source"] == "Open-Meteo forecast"
    )
    assert x["fix"] == {"kind": "swap", "a": "fort", "b": "museum", "a_time": "15:00", "b_time": "10:00",
                        "text": "Swap times with Albert Hall Museum: Amber Fort at 15:00, Albert Hall Museum at 10:00."}  # fmt: skip


def test_rain_without_an_indoor_stop_moves_to_the_driest_window_or_offers_alternatives():
    wet = [[h, 90 if 9 <= h < 12 else 20] for h in range(24)]
    (x,) = alerts.day_alerts(_day([_a("lake", "Nakki Lake", "09:00")], hourly_rain=wet,
                                  best_window={"from": "15:00", "to": "18:00", "rain": 20}))  # fmt: skip
    assert x["fix"]["kind"] == "retime" and x["fix"]["time"] == "15:00"
    (y,) = alerts.day_alerts(_day([_a("lake", "Nakki Lake", "09:00")], weather={"rain": 80}))
    assert y["fix"]["kind"] == "alternatives"  # daily forecast only, nowhere dry to move to


def test_midday_heat_at_an_outdoor_stop():
    day = _day([_a("ghat", "Dashashwamedh Ghat", "12:00"), _a("museum", "Bharat Kala Bhavan", "17:00", "indoor")],
               weather={"rain": 5, "tmax": 39, "feels_max": 42})  # fmt: skip
    (x,) = alerts.day_alerts(day)
    assert x["type"] == "heat" and "42°C" in x["text"] and x["fix"]["kind"] == "swap"
    cool = _day([_a("ghat", "Dashashwamedh Ghat", "06:30")], weather={"rain": 5, "feels_max": 42})
    assert alerts.day_alerts(cool) == []  # early morning: no midday heat


def test_closed_at_the_planned_time_moves_to_an_open_hour():
    day = _day([_a("m", "City Palace", "08:00", "indoor", 60, opening_hours="Mo-Su 09:30-17:00")])
    (x,) = alerts.day_alerts(day)
    assert x["type"] == "closed" and x["source"] == "OpenStreetMap opening hours"
    assert x["fix"] == {
        "kind": "retime",
        "activity": "m",
        "time": "10:00",
        "text": "Move City Palace to 10:00, when it's open.",
    }


def test_an_impossible_leg_suggests_re_timing_the_day():
    day = _day([_a("a", "Fort", "09:00"), _a("b", "Lake", "09:30")],
               issues=[{"type": "overlap", "activity_id": "b", "text": "Lake starts before you can get there from Fort."}])  # fmt: skip
    (x,) = alerts.day_alerts(day)
    assert x["type"] == "leg" and x["fix"] == {"kind": "optimise", "day": 1, "text": x["fix"]["text"]}


def test_only_today_and_the_days_ahead_and_meals_never_alert():
    trip = {"days": [_day([_a("x", "Fort", "10:00")], weather={"rain": 90}),
                     {**_day([_a("y", "Lunch at Rawat", "12:00", "food")], weather={"rain": 90}), "day": 2, "date": "2030-05-02"}]}  # fmt: skip
    assert alerts.disruptions(trip, dt.date(2030, 5, 2)) == []  # day 1 is past; a meal isn't moved for rain
    assert len(alerts.disruptions(trip, dt.date(2030, 5, 1))) == 1


def test_apply_only_what_is_still_suggested(app_client):
    """End to end: the planned trip (Lisbon, rain 80% on day 1 at the castle) shows an alert; applying an unknown or
    stale fix is refused; members can see alerts but only the owner applies."""
    from tests.conftest import parse_sse

    h = {"X-Trip-Owner": app_client.post("/api/trips/owner").json()["token"]}
    trip = parse_sse(app_client.post("/api/trips/plan", json={"prompt": "2 days in Lisbon, food"}, headers=h).text)[-1][
        1
    ]["trip"]
    got = app_client.get(f"/api/trips/{trip['id']}/disruptions?today=2030-05-01", headers=h).json()["disruptions"]
    rain = next(x for x in got if x["type"] == "rain")
    assert rain["day"] == 1 and rain["fix"]["kind"] == "alternatives"  # no indoor stop that day, no hourly forecast
    r = app_client.post(f"/api/trips/{trip['id']}/disruptions/{rain['id']}/apply", json={}, headers=h)
    assert r.status_code == 422  # needs the traveller's choice
    r = app_client.post(f"/api/trips/{trip['id']}/disruptions/nope123/apply", json={}, headers=h)
    assert r.status_code == 409
    stranger = {"X-Trip-Owner": app_client.post("/api/trips/owner").json()["token"]}
    assert app_client.get(f"/api/trips/{trip['id']}/disruptions", headers=stranger).status_code in (403, 404)


def test_apply_a_swap(app_client):
    """The owner confirms the swap: the outdoor stop takes the indoor one's dry slot and vice versa, then the alert
    is gone."""
    from tests.conftest import parse_sse

    h = {"X-Trip-Owner": app_client.post("/api/trips/owner").json()["token"]}
    trip = parse_sse(app_client.post("/api/trips/plan", json={"prompt": "2 days in Lisbon, food"}, headers=h).text)[-1][
        1
    ]["trip"]
    svc = app_client.app.state.trips
    stored = svc.db.get("trips", trip["id"])
    day1 = stored["days"][0]
    castle = next(a for a in day1["activities"] if a["name"].startswith("Castelo"))
    castle["time"] = "09:00"
    museum = {**castle, "id": "museum1", "name": "Museu do Azulejo", "kind": "indoor", "time": "16:00"}
    day1["activities"] = [castle, museum]
    day1["hourly_rain"] = [[hr, 85 if hr < 13 else 10] for hr in range(24)]
    svc.db.patch("trips", trip["id"], {"days": stored["days"]})
    got = app_client.get(f"/api/trips/{trip['id']}/disruptions?today=2030-05-01", headers=h).json()["disruptions"]
    rain = next(x for x in got if x["type"] == "rain" and x["activity"] == castle["id"])
    assert rain["fix"]["kind"] == "swap" and rain["fix"]["b"] == "museum1"
    out = app_client.post(
        f"/api/trips/{trip['id']}/disruptions/{rain['id']}/apply", json={"today": "2030-05-01"}, headers=h
    )
    assert out.status_code == 200
    times = {a["id"]: a["time"] for a in out.json()["trip"]["days"][0]["activities"]}
    assert times[castle["id"]] == "16:00" and times["museum1"] == "09:00"
    assert not [x for x in out.json()["disruptions"] if x["activity"] == castle["id"] and x["type"] == "rain"]
