"""Nested and duplicate stops: one visit, not two (the Munnar case), and the spending level the traveller picked."""

from __future__ import annotations

from safarnama import stops


def _stop(name, lat=None, lng=None, **extra):
    return {"id": name, "name": name, "kind": "outdoor", "time": "09:00", "duration_min": 90, "lat": lat, "lng": lng,
            "label": name, **extra}  # fmt: skip


# Eravikulam National Park's tourist zone (Rajamalai) and Anamudi Peak, which sits inside the park.
PARK = (10.1919, 77.0590)
PEAK = (10.1695, 77.0617)


def test_munnar_peak_inside_the_park_is_one_visit():
    park = _stop("Eravikulam National Park", *PARK, bbox=[10.08, 77.00, 10.28, 77.15])
    peak = _stop("Anamudi Peak", *PEAK)
    museum = _stop("Tata Tea Museum", 10.0889, 77.0595, kind="indoor")
    days = [{"day": 1, "activities": [park, peak]}, {"day": 2, "activities": [museum]}]
    folded = stops.fold_nested(days, "Munnar")
    assert folded == [{"kind": "inside", "stop": "Anamudi Peak", "into": "Eravikulam National Park", "day": "1"}]
    assert [a["name"] for a in days[0]["activities"]] == ["Eravikulam National Park"]
    assert park["includes"] == ["Anamudi Peak"] and "Includes Anamudi Peak." in park["note"]
    assert stops.nested_pairs(days, "Munnar") == []


def test_inside_by_name_without_an_outline():
    """The model often says where a feature is: "Anamudi Peak, Eravikulam National Park"."""
    park = _stop("Eravikulam National Park", *PARK)
    peak = _stop("Anamudi Peak viewpoint", 10.30, 77.20, place_query="Anamudi Peak, Eravikulam National Park, Munnar")
    days = [
        {"day": 1, "activities": [park]},
        {"day": 2, "activities": [peak, _stop("Mattupetty Dam", 10.1065, 77.1236)]},
    ]
    assert stops.fold_nested(days, "Munnar")[0]["kind"] == "inside"
    assert [a["name"] for a in days[1]["activities"]] == ["Mattupetty Dam"]


def test_same_place_twice_keeps_the_first():
    a = _stop("Mattupetty Dam", 10.1065, 77.1236)
    b = _stop("Mattupetty Dam (boating)", 10.1066, 77.1237)
    days = [{"day": 1, "activities": [a]}, {"day": 2, "activities": [b, _stop("Top Station", 10.1250, 77.2450)]}]
    assert stops.fold_nested(days)[0] == {"kind": "duplicate", "stop": "Mattupetty Dam (boating)",
                                          "into": "Mattupetty Dam", "day": "2"}  # fmt: skip
    assert "includes" not in a  # a repeat isn't "included", it's just gone


def test_what_is_kept():
    park = _stop("Eravikulam National Park", *PARK, bbox=[10.08, 77.00, 10.28, 77.15])
    pinned = _stop("Anamudi Peak", *PEAK, pinned=True)  # the traveller asked for it: never folded
    alone = _stop("Lakkam Waterfalls", 10.2400, 77.0900)  # inside the outline but the only stop on its day
    meal = _stop("Lunch at Saravana Bhavan", 10.19, 77.06, kind="food", added="meal")
    days = [{"day": 1, "activities": [park, pinned, meal]}, {"day": 2, "activities": [alone]}]
    assert stops.fold_nested(days, "Munnar") == []
    assert len(days[0]["activities"]) == 3 and len(days[1]["activities"]) == 1


def test_neighbouring_forts_stay_two_visits():
    amber = _stop("Amber Fort", 26.9855, 75.8513)
    jaigarh = _stop("Jaigarh Fort", 26.9851, 75.8456)  # 600 m away, a different fort
    days = [{"day": 1, "activities": [amber, jaigarh]}]
    assert stops.fold_nested(days, "Jaipur") == []


def test_a_big_park_far_away_on_another_day_is_not_a_container():
    park = _stop("Sanjay Gandhi National Park", 19.2147, 72.9106)
    museum = _stop("Chhatrapati Shivaji Maharaj Vastu Sangrahalaya", 19.2200, 72.9150, kind="indoor")
    days = [{"day": 1, "activities": [park]}, {"day": 2, "activities": [museum]}]
    assert stops.fold_nested(days, "Mumbai") == []  # no outline, different day: never guessed


# ── through the planner ───────────────────────────────────────────────────
MUNNAR_REQ = {"destination": "Munnar", "country": "India", "start_date": "2030-05-01", "days": 2, "pace": "balanced"}
MUNNAR_PLAN = {"title": "Munnar", "days": [
    {"day": 1, "theme": "Hills", "activities": [
        {"time": "08:00", "name": "Eravikulam National Park", "kind": "outdoor", "duration_min": 150},
        {"time": "11:30", "name": "Anamudi Peak", "place_query": "Anamudi Peak, Eravikulam National Park", "kind": "outdoor"},
        {"time": "15:00", "name": "Tata Tea Museum", "kind": "indoor"}]},
    {"day": 2, "theme": "Lakes", "activities": [
        {"time": "09:00", "name": "Mattupetty Dam", "kind": "outdoor"},
        {"time": "13:00", "name": "Echo Point", "kind": "outdoor"}]}]}  # fmt: skip


def _munnar_app(settings, replan=None):
    from fastapi.testclient import TestClient

    from safarnama.main import create_app
    from tests.conftest import FakeTools, ScriptedLLM

    class Reader(ScriptedLLM):
        RULES = [("Extract a trip request", MUNNAR_REQ), ("travel planner", MUNNAR_PLAN),
                 ("revise an existing itinerary", replan or {})]  # fmt: skip

    class Map(FakeTools):
        async def geocode_city(self, name, country, region=None):
            return {"name": "Munnar", "country": "India", "lat": 10.0889, "lng": 77.0595, "timezone": "Asia/Kolkata"}

        async def geocode_place(self, query, near):
            spots = {"eravikulam": (*PARK, [10.08, 77.00, 10.28, 77.15]), "anamudi": (*PEAK, None),
                     "tata tea": (10.0889, 77.0595, None), "mattupetty": (10.1065, 77.1236, None),
                     "echo point": (10.1150, 77.1300, None), "gulbenkian": (10.09, 77.06, None)}  # fmt: skip
            for word, (lat, lng, box) in spots.items():
                if word in query.lower():
                    return {"lat": lat, "lng": lng, "label": query.split(",")[0], "name": query.split(",")[0],
                            **({"bbox": box} if box else {})}  # fmt: skip
            return None

    return TestClient(create_app(settings, llm_factory=lambda _: Reader(), tools=Map()))


def _plan(c, **choices):
    from tests.conftest import parse_sse

    h = {"X-Trip-Owner": c.post("/api/trips/owner").json()["token"]}
    events = parse_sse(c.post("/api/trips/plan", json={"prompt": "2 days in Munnar, hills and tea", **choices},
                              headers=h).text)  # fmt: skip
    return h, events, events[-1][1]["trip"]


def test_planner_folds_the_peak_into_the_park(settings):
    with _munnar_app(settings) as c:
        _, events, trip = _plan(c)
        names = [a["name"] for a in trip["days"][0]["activities"]]
        assert "Anamudi Peak" not in names and "Eravikulam National Park" in names
        park = next(a for a in trip["days"][0]["activities"] if a["name"] == "Eravikulam National Park")
        assert park["includes"] == ["Anamudi Peak"]
        assert trip["folded"][0]["stop"] == "Anamudi Peak"
        assert any("folded into one visit" in e[1].get("detail", "") for e in events if e[0] == "step")


def test_replan_keeps_pinned_stops_and_folds_only_changed_days(settings):
    replan = {"explanation": "Rain: tea and a museum.", "changed_days": [{"day": 2, "theme": "Indoors", "activities": [
        {"time": "10:00", "name": "Eravikulam National Park", "kind": "outdoor"},
        {"time": "14:00", "name": "Gulbenkian Tea Gallery", "kind": "indoor"}]}]}  # fmt: skip
    with _munnar_app(settings, replan) as c:
        h, _, trip = _plan(c)
        day2 = trip["days"][1]
        echo = next(a for a in day2["activities"] if a["name"] == "Echo Point")
        c.patch(f"/api/trips/{trip['id']}/activities/{echo['id']}", json={"pinned": True}, headers=h)
        out = c.post(
            f"/api/trips/{trip['id']}/replan", json={"event": "heavy rain all day", "days": [2]}, headers=h
        ).json()
        new2 = [a["name"] for a in out["trip"]["days"][1]["activities"]]
        assert "Echo Point" in new2  # pinned: survives the re-plan
        assert "Eravikulam National Park" not in new2  # already on day 1, which wasn't re-planned
        assert "Gulbenkian Tea Gallery" in new2
        assert [a["name"] for a in out["trip"]["days"][0]["activities"]][0] == "Eravikulam National Park"


def test_picked_spending_level_is_the_trips_stay_level(settings):
    """Picking "Comfortable" costs the trip with comfortable stays, not the cheapest level the number covers."""
    with _munnar_app(settings) as c:
        h, _, trip = _plan(c, budget=14000, currency="INR", travellers=2, stay_level="mid")
        assert trip["stay_level"] == "mid"
        _, _, plain = _plan(c, budget=14000, currency="INR")
        assert "stay_level" not in plain


def test_the_nested_count_uses_the_same_exemptions_as_folding():
    """Meals at one restaurant on two days, or lunch at a café inside a palace's grounds, are not a sight seen twice."""
    palace = _stop("Palace of Versailles", 48.8049, 2.1204, bbox=[48.79, 2.08, 48.83, 2.13])
    cafe = _stop("Lunch at La Petite Venise", 48.8106, 2.1106, kind="food")
    lunch1, lunch2 = _stop("Lunch in Leh", 34.16, 77.58, kind="food"), _stop("Lunch in Leh", 34.16, 77.58, kind="food")
    days = [{"day": 1, "activities": [palace, cafe, lunch1]}, {"day": 2, "activities": [lunch2]}]
    assert stops.fold_nested(days, "Versailles") == []
    assert stops.nested_pairs(days, "Versailles") == []
    fort = _stop("Red Fort", 28.6562, 77.2410)
    again = _stop("Red Fort", 28.6562, 77.2410)  # the same sight on two days still counts
    assert stops.nested_pairs([{"day": 1, "activities": [fort]}, {"day": 2, "activities": [again]}], "Delhi")
