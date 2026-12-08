"""What a planned stop *is*: a real place to find on the map, or a moment of the day that isn't a place.

Models write stops like "Breakfast at Hotel", "Return & Rest at Hotel" or "Drive to Eravikulam National Park". Those
aren't places a map search can (or should) find, so they are never geocoded, never flagged as "not on the map", and
rest doesn't count as a busy day. Real places get several search variants, because model names carry extras that map
search doesn't understand ("Tata Tea Museum (Munnar Tea Museum)", "Stroll through Munnar Market").
"""

from __future__ import annotations

import re
import unicodedata

_STAY_WORDS = (
    r"(?:hotel|homestay|home ?stay|resort|guest ?house|stay|room|accommodation|villa|lodge|airbnb|houseboat|board)"
)
# meals and breaks at wherever the traveller is staying ("Breakfast at Hotel"), not at a named one
_MEAL_AT_STAY = re.compile(
    rf"^(?:\w+\s+){{0,2}}(?:breakfast|brunch|lunch|dinner|tea|coffee|meal|supper)\b(.*)\b{_STAY_WORDS}\b", re.I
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
    return bool(_PLACELESS.search(plain)) or generic(plain)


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
