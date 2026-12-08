"""What a planned stop *is*: a real place to find on the map, or a moment of the day that isn't a place.

Models write stops like "Breakfast at Hotel", "Return & Rest at Hotel" or "Drive to Eravikulam National Park". Those
aren't places a map search can (or should) find, so they are never geocoded, never flagged as "not on the map", and
rest doesn't count as a busy day. Real places get several search variants, because model names carry extras that map
search doesn't understand ("Tata Tea Museum (Munnar Tea Museum)", "Stroll through Munnar Market").
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_STAY_WORDS = (
    r"(?:hotel|homestay|home ?stay|resort|guest ?house|stay|room|accommodation|villa|lodge|airbnb|houseboat|board)"
)
# meals and breaks at wherever the traveller is staying ("Breakfast at Hotel"), not at a named one
_MEAL_AT_STAY = re.compile(
    rf"^(?:\w+\s+){{0,2}}(?:breakfast|brunch|lunch|dinner|tea|coffee|meal|supper)\b(.*)\b{_STAY_WORDS}\b", re.I
)
_OWN_STAY_PLACE = re.compile(
    rf"\b(?:your |the )?{_STAY_WORDS}['’]s\s+(?:restaurant|rooftop|caf[eé]|bar|pool|garden)", re.I
)
_STAY_RE = re.compile(rf"\b{_STAY_WORDS}\b", re.I)
_PLACELESS = re.compile(
    r"^(?:"
    # moving around, arriving, leaving, resting, packing
    r"(?:return|back|head back|go back|check[- ]?in|check[- ]?out|pack|packing|rest|relax|unwind|free time|"
    r"drive|travel|transit|transfer|depart|departure|arrive|arrival|leave|journey|commute|freshen up)\b"
    # getting somewhere by taxi, cab, bus...: "Taxi to Patan", "Cable-car descent & taxi back to Kathmandu"
    r"|.*\b(?:taxi|cab|uber|ola|grab|rickshaw|tuk-?tuk|shuttle|bus|train|flight|ferry|transfer|drive)\s+"
    r"(?:to|back|from|ride to)\b"
    r"|(?:return|airport)\s+(?:taxi|cab|transfer)\b"
    r")",
    re.I,
)
# Typographic dashes and hyphens models like to use ("Cable‑car", "Lunch – Newa cuisine at ...").
_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})
_MEAL_AT = re.compile(r"^(?:breakfast|brunch|lunch|dinner|supper|coffee|tea|drinks|snacks?)\b.*?\bat\s+", re.I)
_ACTIVITY_TAIL = re.compile(r"\s+(?:rafting|trek|trekking|hike|hiking|tour|walk|ride|boating|cruise|visit)$", re.I)


def _plain(name: str | None) -> str:
    return " ".join((name or "").translate(_DASHES).split())


def generic(name: str) -> bool:
    """An activity with no place in it ("Short hike to the summit & viewpoint", "Visit a local market"): place names
    are capitalised (or written in their own script), so a name with neither after its first word names no place."""
    words = re.sub(r"\s*\([^)]*\)", "", _plain(name)).split()[1:]
    return bool(words) and not _named(words)


_REST = re.compile(r"\b(rest|relax|unwind|free time|freshen up|pack|packing)\b", re.I)
_LEADING_VERB = re.compile(
    r"^(?:(?:farewell|welcome|sunset|sunrise|early|late|leisurely|quick)\s+)?"
    r"(?:visit(?: to)?|stroll (?:through|around|in|along)|walk (?:through|around|in|along|to)|explore|exploring|"
    r"tour of|guided tour of|trip to|hike (?:to|up)|boat ride (?:at|on)|boating (?:at|on)|sunset at|sunrise at|"
    r"photo stop at|shopping (?:at|in)|(?:cable-?car |boat |jeep |camel |toy train )?ride (?:to|at|on|up)|breakfast at|brunch at|lunch at|dinner at|coffee at|tea at)\s+",
    re.I,
)


def placeless(name: str) -> bool:
    """True for stops that are a part of the day rather than a place (hotel meals, rest, travel legs)."""
    plain = _plain(name)
    meal = _MEAL_AT_STAY.search(plain)
    if meal and not _named(_STAY_RE.sub("", meal.group(0)).split()[1:]):
        return True  # "Breakfast at Hotel" (but "Lunch at Sundarijal Guesthouse" is a place)
    if _OWN_STAY_PLACE.search(plain):
        return True  # "Dinner at Hotel's Restaurant": wherever they are staying
    return bool(_PLACELESS.search(plain)) or generic(plain)


def bare_name(name: str) -> str:
    """A stop's place name without what the traveller does there: "Visit Blossom Park (boating)" → "Blossom Park"."""
    core = core_name(name)
    return _LEADING_VERB.sub("", core).strip() or core


def _named(words: list[str]) -> bool:
    return any(w[:1].isupper() or w[:1].isdigit() or not w.isascii() for w in words)


def is_rest(name: str) -> bool:
    """Rest, free time or packing: not 'busy' time when judging whether a day is too long."""
    return placeless(name) and bool(_REST.search(name or ""))


def core_name(name: str) -> str:
    """A place's own name without the extras around it: "Lunch at Chotiwala (try the thali)" → "Chotiwala"."""
    core = re.sub(r"\s*\([^)]*\)", "", _plain(name)).strip()
    return (_MEAL_AT.sub("", core).strip() or core).strip(" ,.-")


# Words that say what kind of place it is, not which one ("Ganga View Café" and "Ganga View" are the same place).
_KIND_WORDS = {"the", "a", "and", "of", "at", "by", "cafe", "restaurant", "dhaba", "bar", "kitchen", "house", "eatery",
               "shop", "stall", "corner", "point", "bakery", "sweets", "sweet", "food", "foods", "hotel", "canteen",
               "bistro", "diner", "pub", "grill", "centre", "center", "co", "company"}  # fmt: skip


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", folded)


def same_place(wanted: str, found: str | None) -> bool:
    """Whether the map's answer is the place that was asked for (by name), not just something near it: most of the
    distinctive words of the wanted name appear in the found one. Accents and "Café"/"Restaurant" don't count."""
    want, got = _words(wanted), set(_words(found or ""))
    key = [w for w in want if w not in _KIND_WORDS]
    if not key or not got:
        return False  # "Restaurant" or "The Cafe" names no place: never matched to whichever one the map has
    return sum(1 for w in key if w in got) / len(key) >= 0.6


# Words for the kind of place, not which one: "Chandrashila Ashram" and "Kashyap Ashram bus stop" are different places.
_PLACE_TYPES = {"ashram", "temple", "mandir", "math", "ghat", "ghats", "market", "bazaar", "bazar", "fort", "palace", "museum",
                "park", "garden", "gardens", "lake", "beach", "church", "mosque", "masjid", "gurudwara", "gate", "station",
                "stop", "bus", "road", "street", "square", "bridge", "point", "hill", "hills", "falls", "camp", "resort",
                "village", "city", "old", "new", "national", "sanctuary", "reserve", "monastery", "cave", "caves"}  # fmt: skip
# What a traveller does there, not where: "Lakshman Jhula Walk" and a hostel in town share no place word.
_DOING_WORDS = {"visit", "walk", "tour", "trek", "hike", "session", "explore", "exploration", "local", "day", "trip",
                "ride", "class", "experience", "evening", "morning", "sunset", "sunrise", "view", "try", "see", "with",
                "in", "on", "to", "for", "from", "near"}  # fmt: skip


def related(found: str | None, *names: str | None, town: str = "") -> bool:
    """Whether a map result has anything to do with a thing to do: it shares at least one distinctive word with the
    place or the activity's name (the town's own name doesn't count). Rejects "a railway line near the rapids"."""
    got = set(_words(found or ""))
    skip = _KIND_WORDS | _DOING_WORDS | _PLACE_TYPES | set(_words(town))
    return any(w in got for n in names for w in _words(n or "") if w not in skip and len(w) >= 3)


def place_queries(name: str, place_query: str | None, city: str) -> list[str]:
    """Map-search phrases for a stop, most specific first, without duplicates."""
    name = _plain(name)
    core = re.sub(r"\s*\([^)]*\)", "", name).strip()
    core = _MEAL_AT.sub("", core).strip() or core  # "Lunch - Newa cuisine at Bhojan Griha" → "Bhojan Griha"
    core = _LEADING_VERB.sub("", core).strip() or core
    first = re.split(r"\s+(?:&|and|-|/|\+)\s+", core)[0].strip()
    bare = _ACTIVITY_TAIL.sub("", first).strip()  # "Trishuli River Rafting" → "Trishuli River"
    alias = re.search(r"\(([^)]+)\)", name)
    alias_text = alias and re.sub(r"^(?:e\.g\.,?|i\.e\.,?|aka|or)\s+", "", alias.group(1).strip(), flags=re.I)
    out: list[str] = []
    for q in (_plain(place_query), f"{core}, {city}", f"{first}, {city}", f"{bare}, {city}",
              alias_text and f"{alias_text}, {city}"):  # fmt: skip
        q = (q or "").strip()
        if len(q) >= 4 and q.lower() not in (x.lower() for x in out):
            out.append(q)
    return out


# ── Nested and duplicate stops ───────────────────────────────────────────────
# A stop inside another stop's area ("Anamudi Peak" inside "Eravikulam National Park") is one visit, not two: the
# traveller can't do the park in the morning and its peak as a separate trip in the afternoon. Areas are the kinds of
# place you spend a visit inside; what sits in them is what you see while you're there.
_AREA = re.compile(
    r"\b(?:national park|wildlife sanctuary|bird sanctuary|sanctuary|nature reserve|tiger reserve|biosphere reserve|"
    r"reserve forest|botanical gardens?|fort(?: complex)?|palace(?: complex)?|temple complex|heritage village|"
    r"zoo(?:logical park)?|campus)\b",
    re.I,
)
# What you see inside a park while visiting it. The map's outline of an area is only a box, and a park's box can
# hold the whole town next to it, so a box (or nearness) alone never folds a museum or a café into a park.
_FEATURE = re.compile(
    r"\b(?:peak|summit|view ?point|viewpoint|falls|waterfalls?|trail|meadows?|grasslands?|ridge|top|safari|"
    r"zone|lake|pond|cave|caves|gorge|valley|point)\b",
    re.I,
)
_NEAR_SAME_M = 120  # two pins this close with the same name are the same place
_INSIDE_KM = 1.5  # with no outline from the map: a feature this close to a park's pin, same day, is part of the visit


def _km(a: dict[str, Any], b: dict[str, Any]) -> float:
    from math import asin, cos, radians, sin, sqrt

    la1, lo1, la2, lo2 = map(radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def _pinned(a: dict[str, Any]) -> bool:
    return a.get("lat") is not None and a.get("lng") is not None


def _in_box(a: dict[str, Any], box: list[float] | None) -> bool:
    """box = [south, west, north, east] (the map's outline of an area, when it has one)."""
    if not box or len(box) != 4 or not _pinned(a):
        return False
    s, w, n, e = box
    return s <= a["lat"] <= n and w <= a["lng"] <= e


def _key_words(name: str, town: str) -> set[str]:
    skip = _KIND_WORDS | _DOING_WORDS | _PLACE_TYPES | set(_words(town)) | {"wildlife", "complex", "heritage"}
    return {w for w in _words(core_name(name)) if w not in skip and len(w) >= 3}


def inside(inner: dict[str, Any], area: dict[str, Any], town: str = "", *, same_day: bool = True) -> bool:
    """Whether `inner` is seen while visiting `area`: the area is a park, fort, palace…, and the inner stop names it
    ("Anamudi Peak, Eravikulam National Park"), or is a natural feature (a peak, falls, a viewpoint) inside the map's
    outline of it (same day) or, with no outline, right by it (same day). Never two areas side by side, never a stop
    with itself."""
    if inner is area or not _AREA.search(core_name(area.get("name", ""))):
        return False
    if _AREA.search(core_name(inner.get("name", ""))) and not same_place(area.get("name", ""), inner.get("name", "")):
        if not _in_box(inner, area.get("bbox")):
            return False  # "Amber Fort" and "Jaigarh Fort" are two visits, even though they're neighbours
    words = _key_words(area.get("name", ""), town)
    mentions = bool(words) and words <= set(_words(f"{inner.get('name', '')} {inner.get('place_query') or ''}"))
    if mentions and not same_place(inner.get("name", ""), area.get("name", "")):
        return True
    if not _FEATURE.search(core_name(inner.get("name", ""))) or inner.get("kind") in ("indoor", "food"):
        return False
    if not same_day:
        return False  # a box is coarse: on another day only the stop's own words ("…, Eravikulam National Park") count
    if _in_box(inner, area.get("bbox")):
        return True
    return _pinned(inner) and _pinned(area) and not area.get("bbox") and _km(inner, area) <= _INSIDE_KM


def duplicate(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The same place twice: the same name both ways, or two pins a few steps apart that the map calls the same."""
    if a is b or placeless(a.get("name", "")) or placeless(b.get("name", "")):
        return False
    na, nb = core_name(a.get("name", "")), core_name(b.get("name", ""))
    if same_place(na, nb) and same_place(nb, na):
        return True
    close = _pinned(a) and _pinned(b) and _km(a, b) * 1000 <= _NEAR_SAME_M
    return bool(close and a.get("label") and a.get("label") == b.get("label"))


def fold_nested(days: list[dict[str, Any]], town: str = "", only_days: set[int] | None = None) -> list[dict[str, str]]:
    """Fold each stop that is a duplicate of, or inside, another stop of the trip into that stop, in place: it leaves
    its day and the stop it belongs to says what it includes. Kept as they are: stops the traveller pinned (they asked
    for them), meals and moments, and a stop whose day would be left with nothing to see. Returns what was folded."""
    folded: list[dict[str, str]] = []
    stops = [(d, a) for d in days for a in d.get("activities", []) if a.get("kind") != "transit"
             and not a.get("placeless") and not placeless(a.get("name", ""))]  # fmt: skip
    gone: set[int] = set()
    for i, (day, inner) in enumerate(stops):
        if inner.get("pinned") or inner.get("added") or inner.get("kind") == "food" or id(inner) in gone:
            continue
        if only_days is not None and day.get("day") not in only_days:
            continue
        for j, (host_day, host) in enumerate(stops):
            if host is inner or id(host) in gone:
                continue
            same_day = host_day is day
            dup = j < i and duplicate(host, inner)
            if not (dup or inside(inner, host, town, same_day=same_day)):
                continue
            left = [a for a in day["activities"] if a is not inner and not a.get("placeless")
                    and not placeless(a.get("name", "")) and a.get("kind") != "transit"]  # fmt: skip
            if not same_day and not left:
                break  # the only thing that day: keep it rather than empty the day
            day["activities"] = [a for a in day["activities"] if a is not inner]
            gone.add(id(inner))
            if not dup:
                host["includes"] = [*host.get("includes", []), inner["name"]][:6]
                note = (host.get("note") or "").strip()
                extra = f"Includes {inner['name']}."
                host["note"] = f"{note} {extra}".strip() if extra not in note else note
            folded.append({"kind": "duplicate" if dup else "inside", "stop": inner["name"], "into": host["name"],
                           "day": str(day.get("day"))})  # fmt: skip
            break
    return folded


def nested_pairs(days: list[dict[str, Any]], town: str = "") -> list[tuple[str, str, str]]:
    """For evaluation: every (kind, stop, other) pair still in a plan that fold_nested would have folded. The same
    exemptions apply: a meal, or a stop the traveller pinned or added, is never counted as the one to fold (two
    lunches at one restaurant, or lunch at a café inside a palace's grounds, are meals, not a sight seen twice)."""
    stops = [(d, a) for d in days for a in d.get("activities", []) if a.get("kind") != "transit"
             and not a.get("placeless") and not placeless(a.get("name", ""))]  # fmt: skip

    def foldable(x: dict[str, Any]) -> bool:
        return not (x.get("pinned") or x.get("added") or x.get("kind") == "food")

    out = []
    for i, (d1, a) in enumerate(stops):
        for d2, b in stops[i + 1 :]:
            if duplicate(a, b):
                if foldable(b):
                    out.append(("duplicate", b["name"], a["name"]))
            elif inside(b, a, town, same_day=d1 is d2):
                if foldable(b):
                    out.append(("inside", b["name"], a["name"]))
            elif inside(a, b, town, same_day=d1 is d2) and foldable(a):
                out.append(("inside", a["name"], b["name"]))
    return out
