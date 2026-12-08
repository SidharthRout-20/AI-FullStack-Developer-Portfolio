"""The travel guide: stays, food, things to do and their usual costs, checked on the map, and what the trip will
likely cost against the budget. The model is always scripted (no live calls)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from safarnama import guide as trip_guide
from safarnama.main import create_app
from tests.conftest import FakeTools

GUIDE = {
    "destinations": [{
        "destination": "Lisbon",
        "stay": [{"area": "Alfama", "why": "Old town, walkable", "tiers": [
            {"tier": "budget", "kind": "guest house", "per_night": {"min": 4000, "max": 6000}},
            {"tier": "mid", "kind": "3-star hotel", "per_night": {"min": 9000, "max": 14000}},
            {"tier": "premium", "kind": "boutique hotel", "per_night": {"min": 20000, "max": 30000}}]}],
        "food": [{"dish": "Pastel de nata", "what": "Custard tart", "where": "Pastéis de Belém", "popular": True,
                  "per_person": {"min": 150, "max": 300}},
                 {"dish": "Bifana", "what": "Pork sandwich", "where": "Nowhere Tasca", "per_person": {"min": 300, "max": 500}}],
        "things": [{"name": "Tram 28 ride", "type": "local", "what": "Through the old town", "where": "Martim Moniz",
                    "minutes": 60, "cost": {"min": 300, "max": 350}, "per": "person"},
                   {"name": "Nowhere fado night", "type": "culture", "where": "Nowhere Hall", "cost": {"min": 2500, "max": 4000}}],
        "around": [{"mode": "Metro", "fare": {"min": 150, "max": 200}, "per": "person"}],
        "daily": {"food_per_person": {"min": 2000, "max": 3500}, "local_transport": {"min": 600, "max": 1200}},
        "tips": ["Carry coins for trams"],
    }],
    "getting_there": [{"mode": "flight", "what": "Via a Gulf hub", "fare": {"min": 45000, "max": 70000}, "per": "person", "hours": 14}],
    "stop_costs": [{"id": "not-a-stop", "cost": {"min": 1, "max": 2}}],
}  # fmt: skip
REQ = {
    "destination": "Lisbon",
    "country": "Portugal",
    "start_date": "2030-05-01",
    "days": 2,
    "interests": [],
    "pace": "balanced",
}
PLAN = {"title": "Lisbon", "summary": "", "tips": [], "days": [
    {"day": 1, "theme": "Old town", "activities": [{"time": "09:00", "name": "Castelo de São Jorge", "kind": "outdoor", "duration_min": 120}]},
    {"day": 2, "theme": "Belém", "activities": [{"time": "10:00", "name": "Jerónimos Monastery", "kind": "indoor"}]}]}  # fmt: skip


class LLM:
    def __init__(self):
        self.guide_calls = 0

    async def complete(self, system, messages, *, short=False):
        if "travel guide" in system:
            self.guide_calls += 1
            return json.dumps(GUIDE)
        if "Extract a trip request" in system:
            return json.dumps(REQ)
        if "travel planner" in system:
            return json.dumps(PLAN)
        return "{}"

    async def stream(self, system, messages):
        yield await self.complete(system, messages)


class CrueltyLLM(LLM):
    """A model that ignores the prompt and suggests an elephant ride."""

    async def complete(self, system, messages, *, short=False):
        if "travel guide" in system:
            g = json.loads(json.dumps(GUIDE))
            g["destinations"][0]["things"].insert(0, {"name": "Elephant Safari", "type": "adventure",
                                                      "what": "Guided ride on elephants", "where": "Elephant Village",
                                                      "cost": {"min": 1500, "max": 2000}})  # fmt: skip
            return json.dumps(g)
        return await super().complete(system, messages, short=short)


class Tools(FakeTools):
    async def geocode_place(self, query, near):
        if "Nowhere" in query:
            return None
        spread = 0.001 * (len(query) % 50)  # different places land in different spots (the real map does too)
        return {"lat": near[0] + spread, "lng": near[1] + spread, "label": query}


@pytest.fixture
def env(settings):
    llm = LLM()
    app = create_app(settings, llm_factory=lambda _: llm, tools=Tools())
    with TestClient(app) as c:
        yield c, llm


def owner(c):
    return {"X-Trip-Owner": c.post("/api/trips/owner").json()["token"]}


def test_the_guide_names_only_places_the_map_knows_and_is_made_once(env):
    c, llm = env
    h = owner(c)
    trip = c.post("/api/trips", json={"destinations": [{"name": "Lisbon", "days": 3}], "start_date": "2030-05-01",
                                      "travellers": 2, "budget": 90000, "currency": "INR"}, headers=h).json()  # fmt: skip
    t = f"/api/trips/{trip['id']}"
    assert c.get(f"{t}/guide", headers=h).status_code == 404
    r = c.post(f"{t}/guide", json={"origin": "Mumbai"}, headers=h)
    assert r.status_code == 200, r.text
    g = r.json()["guide"]
    food = {f["dish"]: f for f in g["destinations"][0]["food"]}
    assert food["Pastel de nata"]["where"] == "Pastéis de Belém" and food["Pastel de nata"]["lat"] is not None
    assert food["Bifana"]["where"] == ""  # an eatery the map doesn't know is never named
    things = {x["name"]: x for x in g["destinations"][0]["things"]}
    assert things["Nowhere fado night"]["lat"] is None and things["Tram 28 ride"]["lat"] is not None
    assert g["stop_costs"] == [] and g["origin"] == "Mumbai" and g["estimates"] is True and g["currency"] == "INR"
    est = r.json()["estimate"]
    assert set(est["levels"]) == {"budget", "mid", "premium"} and est["chosen"] in est["levels"]
    assert c.get(f"{t}/guide", headers=h).json()["guide"]["origin"] == "Mumbai"
    c.post(f"{t}/guide", json={}, headers=h)
    assert llm.guide_calls == 1  # kept on the trip, not made again


def test_a_thing_from_the_guide_goes_into_a_day_with_its_usual_cost(env):
    c, _ = env
    h = owner(c)
    trip = c.post("/api/trips", json={"destinations": [{"name": "Lisbon", "days": 2}], "start_date": "2030-05-01",
                                      "travellers": 2, "currency": "INR"}, headers=h).json()  # fmt: skip
    t = f"/api/trips/{trip['id']}"
    c.post(f"{t}/guide", json={}, headers=h)
    r = c.post(f"{t}/guide/add", json={"kind": "thing", "index": 0, "day": 1}, headers=h)
    assert r.status_code == 200, r.text
    stop = next(a for a in r.json()["trip"]["days"][0]["activities"] if a["name"] == "Tram 28 ride")
    assert stop["added"] == "guide" and stop["duration_min"] == 60
    assert {"id": stop["id"], "cost": {"min": 300, "max": 350}, "per": "person"} in r.json()["guide"]["stop_costs"]
    assert r.json()["estimate"]["levels"]["mid"]["parts"]["things"] == [600, 700]  # two people
    r = c.post(f"{t}/guide/add", json={"kind": "food", "index": 0, "day": 2}, headers=h)
    assert any(
        a["name"] == "Pastéis de Belém" and a["kind"] == "food" for a in r.json()["trip"]["days"][1]["activities"]
    )
    assert c.post(f"{t}/guide/add", json={"kind": "thing", "index": 0, "day": 2}, headers=h).status_code == 409  # twice
    assert (
        c.post(f"{t}/guide/add", json={"kind": "thing", "index": 1, "day": 1}, headers=h).status_code == 422
    )  # no pin
    assert c.post(f"{t}/guide/add", json={"kind": "thing", "index": 9, "day": 1}, headers=h).status_code == 404


def test_the_estimate_adds_up_and_picks_the_stay_level_the_budget_covers():
    trip = {
        "party": {"travellers": 3}, "budget": {"total": 150000},
        "destinations": [{"name": "Lisbon", "start_day": 1, "end_day": 3}],
        "days": [{"day": d, "activities": [{"id": f"s{d}", "kind": "outdoor"}, {"id": f"m{d}", "kind": "food"}]} for d in (1, 2, 3)],
    }  # fmt: skip
    g = {**GUIDE, "stop_costs": [{"id": "s1", "cost": {"min": 500, "max": 800}, "per": "person"},
                                 {"id": "m1", "cost": {"min": 900, "max": 900}, "per": "person"},
                                 {"id": "s2", "cost": {"min": 0, "max": 0}, "per": "free"},
                                 {"id": "s3", "cost": {"min": 2000, "max": 2000}, "per": "group"}]}  # fmt: skip
    mid = trip_guide.estimate(trip, g, "mid")
    # 3 people → 2 rooms; 3 days → 2 nights; mid rooms 9,000-14,000
    assert mid["parts"]["stay"] == [36000, 56000] and mid["rooms"] == 2
    assert mid["parts"]["food"] == [18000, 31500]  # 3 days × 3 people × 2,000-3,500
    assert mid["parts"]["local"] == [1800, 3600]
    assert mid["parts"]["things"] == [3500, 4400]  # 3 × 500-800 + a group ticket; the meal is in food
    assert mid["parts"]["getting_there"] == [270000, 420000]  # 3 people, there and back
    assert mid["status"] == "over"
    no_flight = {**g, "getting_there": []}
    best = trip_guide.estimate(trip, no_flight)
    assert best["tier"] == "mid" and best["status"] == "fits"  # premium would go over 150,000
    assert trip_guide.estimate(trip, no_flight, "premium")["status"] == "tight"
    assert trip_guide.estimate({**trip, "budget": {}}, no_flight)["status"] is None
    tight = trip_guide.estimate({**trip, "budget": {"total": 60000}}, no_flight)
    assert tight["tier"] == "budget"  # nothing surely fits: the level most likely to fit, not the priciest
    named = {**no_flight, "destinations": [{**no_flight["destinations"][0], "destination": "Lisbon, Portugal"}]}
    assert trip_guide.estimate(trip, named, "mid")["parts"]["stay"] == [36000, 56000]  # matched by name, not left out


def test_a_place_is_looked_up_by_its_own_name_not_its_directions():
    assert trip_guide.place_name("Mango Tree Cooking Studio, near Saheliyon-ki-Bari") == "Mango Tree Cooking Studio"
    assert trip_guide.place_name("Natraj Dining Hall near Bapu Bazaar") == "Natraj Dining Hall"
    assert trip_guide.place_name("Lake Pichola jetty - City Palace side") == "Lake Pichola jetty"
    assert trip_guide.place_name("Johnson's Cafe") == "Johnson's Cafe"
    assert trip_guide.place_name("") == ""


def test_one_odd_label_never_throws_away_the_guide():
    g = trip_guide.Guide.model_validate({"destinations": [{"destination": "Udaipur",
        "stay": [{"area": "Old City", "tiers": [{"tier": "Luxury", "per_night": {"min": 9000, "max": 15000}}]}],
        "things": [{"name": "Lake cruise", "type": "Boat ride / sightseeing", "per": "per boat"},
                   {"name": "Ropeway", "type": "Adventure!", "per": "Per person"}, {"name": "Temple", "type": "heritage", "per": "No fee"}],
        "around": [{"mode": "Auto", "per": "per ride"}]}]})  # fmt: skip
    d = g.destinations[0]
    assert d.stay[0].tiers[0].tier == "premium"
    assert [(t.type, t.per) for t in d.things] == [("culture", "group"), ("adventure", "person"), ("culture", "free")]
    assert d.around[0].per == "trip"


class FlakyTools(Tools):
    """A map service that's busy for the first guide, then answers."""

    def __init__(self):
        self.down = True

    async def geocode_place(self, query, near):
        return None if self.down else await super().geocode_place(query, near)


def test_places_missed_while_the_map_was_busy_are_pinned_on_the_next_visit(settings):
    llm, tools = LLM(), FlakyTools()
    app = create_app(settings, llm_factory=lambda _: llm, tools=tools)
    with TestClient(app) as c:
        h = owner(c)
        trip = c.post("/api/trips", json={"destinations": [{"name": "Lisbon", "days": 2}], "start_date": "2030-05-01"},
                      headers=h).json()  # fmt: skip
        t = f"/api/trips/{trip['id']}"
        g = c.post(f"{t}/guide", json={}, headers=h).json()["guide"]
        food = g["destinations"][0]["food"][0]
        assert food["where"] == "" and food["lat"] is None  # not named while unchecked
        tools.down = False
        g = c.get(f"{t}/guide", headers=h).json()["guide"]
        food = g["destinations"][0]["food"][0]
        assert food["where"] == "Pastéis de Belém" and food["lat"] is not None and g["repairs"] == 1
        assert any(x["lat"] is not None for x in g["destinations"][0]["things"])
        assert c.get(f"{t}/guide", headers=h).json()["guide"]["repairs"] == 1  # nothing left to repair


def test_a_map_answer_counts_only_when_it_is_that_place():
    from safarnama import stops

    assert stops.same_place("Ganga View Café", "Ganga view cafe")  # accents and "Café" don't matter
    assert stops.same_place("Pure Soul Café", "pure soul")
    assert not stops.same_place("The Sitting Elephant", "Little Buddha Café")  # another business nearby
    assert not stops.same_place("Laxman Jhula market", "Rishikesh Hostel")
    assert not stops.same_place("Restaurant", "Spice Restaurant")  # a generic word is no name
    assert not stops.same_place("The Cafe", "The Cafe")
    assert stops.related("Beatles Ashram", "Chaurasi Kutia", "Visit to Beatles Ashram (Chaurasi Kutia)")
    assert stops.related("Neer Gahr Waterfall", "Neer Garh", "Neer Garh Waterfall Trek")
    assert not stops.related("Rishikesh-Devprayag New Line", "Shivpuri Rapids", "White-water Rafting", town="Rishikesh")
    assert not stops.related("Rishikesh Hostel", "Lakshman Jhula", "Lakshman Jhula Walk", town="Rishikesh")


class WrongNeighbourTools(Tools):
    """A map that answers every eatery search with the café next door."""

    async def geocode_place(self, query, near):
        hit = await super().geocode_place(query, near)
        return hit and {**hit, "name": "Café Next Door"} if "Belém" in query else hit


def test_an_eatery_never_gets_another_business_pin(settings):
    app = create_app(settings, llm_factory=lambda _: LLM(), tools=WrongNeighbourTools())
    with TestClient(app) as c:
        h = owner(c)
        trip = c.post("/api/trips", json={"destinations": [{"name": "Lisbon", "days": 2}], "start_date": "2030-05-01"},
                      headers=h).json()  # fmt: skip
        g = c.post(f"/api/trips/{trip['id']}/guide", json={}, headers=h).json()["guide"]
        nata = next(f for f in g["destinations"][0]["food"] if f["dish"] == "Pastel de nata")
        assert nata["where"] == "" and nata["lat"] is None and nata["where_unchecked"] == "Pastéis de Belém"


def test_every_model_task_safarnaama_uses_is_declared():
    """An undeclared task gets the router's generic default (no JSON mode, default output budget)."""
    import re
    from pathlib import Path

    from appcore.llm.classify import TASKS
    from safarnama import tasks  # noqa: F401 - registers the tasks

    src = Path(trip_guide.__file__).parent
    used = {m for f in src.glob("*.py") for m in re.findall(r'task="(tripweaver\.[a-z_]+)"', f.read_text("utf-8"))}
    assert used and used <= set(TASKS), sorted(used - set(TASKS))


def test_the_stay_level_the_owner_picks_is_saved_on_the_trip_for_everyone(env):
    c, _ = env
    h = owner(c)
    trip = c.post("/api/trips", json={"destinations": [{"name": "Lisbon", "days": 3}], "start_date": "2030-05-01",
                                      "travellers": 2, "budget": 90000, "currency": "INR"}, headers=h).json()  # fmt: skip
    t = f"/api/trips/{trip['id']}"
    est = c.post(f"{t}/guide", json={}, headers=h).json()["estimate"]
    other = next(x for x in est["levels"] if x != est["chosen"])
    assert est["picked"] is False and est["suggested"] == est["chosen"]
    assert c.patch(t, json={"stay_level": other}, headers=h).json()["stay_level"] == other
    est = c.get(f"{t}/guide", headers=h).json()["estimate"]
    assert est["chosen"] == other and est["picked"] is True
    share = c.post(f"{t}/share/rotate", headers=h).json()["share_key"]
    # a travel companion with the share link sees the same level
    assert c.get(f"{t}/guide", headers={"X-Trip-Share": share}).json()["estimate"]["chosen"] == other
    c.patch(t, json={"stay_level": "auto"}, headers=h)
    est = c.get(f"{t}/guide", headers=h).json()["estimate"]
    assert est["picked"] is False and est["chosen"] == est["suggested"]
    assert c.patch(t, json={"stay_level": "palace"}, headers=h).status_code == 422


def test_the_guide_never_suggests_riding_or_watching_exploited_animals(settings):
    assert trip_guide.humane({"destinations": [{"things": [
        {"name": "Elephant Safari"}, {"name": "Amber Fort elephant ride"}, {"name": "Riding an elephant at Amer"},
        {"name": "Snake charmer show"}, {"name": "Tiger safari", "what": "Jeep safari in the park"},
        {"name": "Elephant Conservation Centre", "what": "Watch rescued elephants from the viewing deck"},
    ]}]}) == 4  # fmt: skip
    app = create_app(settings, llm_factory=lambda _: CrueltyLLM(), tools=Tools())
    with TestClient(app) as c:
        h = owner(c)
        trip = c.post("/api/trips", json={"destinations": [{"name": "Lisbon", "days": 2}], "start_date": "2030-05-01"},
                      headers=h).json()  # fmt: skip
        g = c.post(f"/api/trips/{trip['id']}/guide", json={}, headers=h).json()["guide"]
        names = [t["name"] for t in g["destinations"][0]["things"]]
        assert "Elephant Safari" not in names and "Tram 28 ride" in names


# ── edge cases a friend hit on the live site: a whole country as the destination, a remote starting point ─────────
class CountryLLM(LLM):
    """Reads "3 days in Pakistan" the way the prompt asks: Lahore, with what was named kept as "broad"."""

    def __init__(self, keep_country=False):
        super().__init__()
        self.keep_country = keep_country

    async def complete(self, system, messages, *, short=False):
        if "Extract a trip request" in system:
            place = "Pakistan" if self.keep_country else "Lahore"
            return json.dumps({**REQ, "destination": place, "country": "Pakistan", "broad": "Pakistan"})
        if "travel guide" in system:
            g = json.loads(json.dumps(GUIDE))
            g["destinations"][0]["destination"] = "Lahore"
            g["getting_there"] = [
                {"mode": "flight", "what": "Bhubaneswar to Lahore with a change in Dubai, then taxi to the old city", "fare": {"min": 30000, "max": 45000}, "per": "person", "hours": 11},
                {"mode": "train", "what": "Howrah-Lahore rail via New Delhi", "fare": {"min": 15000, "max": 22000}, "per": "person", "hours": 30},
                {"mode": "bus", "what": "Bus to Amritsar, cross at Wagah", "fare": {"min": 8000, "max": 12000}, "per": "person", "hours": 40},
            ]  # fmt: skip
            return json.dumps(g)
        return await super().complete(system, messages, short=short)


class PakistanTools(Tools):
    def __init__(self, country_centre=False):
        self.country_centre = country_centre

    async def geocode_city(self, name, country, region=None):
        if name.startswith("Kalimela"):
            return {"name": "Kalimela", "country": "India", "lat": 18.07, "lng": 81.75, "timezone": "Asia/Kolkata"}
        hit = {"name": name, "country": "Pakistan", "lat": 31.55, "lng": 74.34, "timezone": "Asia/Karachi"}
        return {**hit, "lat": 30.0, "lng": 70.0, "scope": "country"} if self.country_centre else hit


def _plan(c, h, prompt):
    r = c.post("/api/trips/plan", json={"prompt": prompt, "party": "couple"}, headers=h)
    events = [ln for ln in r.text.splitlines() if ln.startswith(("event:", "data:"))]
    return r.text, events


def test_a_whole_country_is_planned_around_its_best_known_city_and_says_so(settings):
    app = create_app(settings, llm_factory=lambda _: CountryLLM(), tools=PakistanTools())
    with TestClient(app) as c:
        h = owner(c)
        text, _ = _plan(c, h, "3 days in Pakistan, from 2030-05-01, for a couple")
        assert "Pakistan is a whole country: planning around Lahore" in text and "event: done" in text


def test_a_country_centre_point_is_never_planned_around(settings):
    """If the model keeps the country anyway, the map answers with its centre point: refuse with a clear way out."""
    app = create_app(
        settings, llm_factory=lambda _: CountryLLM(keep_country=True), tools=PakistanTools(country_centre=True)
    )
    with TestClient(app) as c:
        h = owner(c)
        text, _ = _plan(c, h, "3 days in Pakistan, from 2030-05-01, for a couple")
        assert "event: error" in text and "is a whole country" in text and "event: done" not in text


def test_a_restricted_border_loses_its_invented_overland_routes_and_warns(settings):
    app = create_app(settings, llm_factory=lambda _: CountryLLM(), tools=PakistanTools())
    with TestClient(app) as c:
        h = owner(c)
        trip = c.post("/api/trips", json={"destinations": [{"name": "Lahore", "country": "Pakistan", "days": 2}],
                                          "start_date": "2030-05-01"}, headers=h).json()  # fmt: skip
        g = c.post(f"/api/trips/{trip['id']}/guide", json={"origin": "Kalimela, Malkangiri"}, headers=h).json()["guide"]
        assert [w["mode"] for w in g["getting_there"]] == ["flight"]  # the invented train and bus are gone
        assert g["border"]["level"] == "warn" and "India and Pakistan" in g["border"]["note"]


def test_any_other_border_gets_a_visa_note_and_a_home_trip_none(settings):
    from safarnama import guide as tg

    data = {"getting_there": [{"mode": "train", "what": "Eurostar"}]}
    tg.border(data, "United Kingdom", "France")
    assert data["border"]["level"] == "info" and "visa" in data["border"]["note"] and data["getting_there"]
    tg.border(data, "India", "India")
    assert data["border"] is None
    tg.border(data, "UK", "United Kingdom")  # the same country under another name
    assert data["border"] is None


class RenamingTools(Tools):
    """A map that answers every search with its own name for the place."""

    async def geocode_place(self, query, near):
        hit = await super().geocode_place(query, near)
        return hit and {**hit, "name": f"{query} (map name)"}


def test_a_planned_stop_keeps_its_own_name_whatever_the_map_calls_it(settings):
    app = create_app(settings, llm_factory=lambda _: LLM(), tools=RenamingTools())
    with TestClient(app) as c:
        h = owner(c)
        r = c.post("/api/trips/plan", json={"prompt": "2 days in Lisbon from 2030-05-01", "party": "couple"}, headers=h)
        trip = json.loads(
            next(ln for ln in r.text.split("event: done", 1)[1].splitlines() if ln.startswith("data:"))[5:]
        )["trip"]
        names = [a["name"] for d in trip["days"] for a in d["activities"]]
        assert "Castelo de São Jorge" in names and not any("(map name)" in n for n in names)


def test_a_shared_word_for_the_kind_of_place_is_no_match():
    from safarnama import stops

    assert not stops.related(
        "Kashyap Ashram private bus stop", "Chandrashila Ashram", "Visit Chandrashila Ashram", town="Rishikesh"
    )
    assert stops.related(
        "Parmarth Niketan", "Parmarth Niketan Ashram", "Evening aarti at Parmarth Niketan", town="Rishikesh"
    )


class QuietCountryLLM(CountryLLM):
    """Reads "Pakistan" as Lahore but forgets to say what was named."""

    async def complete(self, system, messages, *, short=False):
        if "Extract a trip request" in system:
            return json.dumps({**REQ, "destination": "Lahore", "country": "Pakistan"})
        return await super().complete(system, messages, short=short)


def test_the_country_note_shows_even_when_the_model_forgets_to_say_it(settings):
    app = create_app(settings, llm_factory=lambda _: QuietCountryLLM(), tools=PakistanTools())
    with TestClient(app) as c:
        text, _ = _plan(c, owner(c), "3 days in Pakistan, from 2030-05-01, for a couple")
        assert "Pakistan is a whole country: planning around Lahore" in text
    from safarnama.service import _mentions

    assert _mentions("3 days in Goa, India", "Goa") and not _mentions("3 days in Goa", "Go")


def test_a_map_search_that_did_not_answer_asks_to_retry_instead_of_saying_the_place_is_missing(settings):
    from safarnama.service import ProviderBusy

    class DownTools(PakistanTools):
        async def geocode_city(self, name, country, region=None):
            raise ProviderBusy("the place search didn't answer")

    app = create_app(settings, llm_factory=lambda _: CountryLLM(), tools=DownTools())
    with TestClient(app) as c:
        text, _ = _plan(c, owner(c), "3 days in Lahore, from 2030-05-01, for a couple")
        assert "event: error" in text and "try again in a minute" in text and "Couldn't find" not in text
