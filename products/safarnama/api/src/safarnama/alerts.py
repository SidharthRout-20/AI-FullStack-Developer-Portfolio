"""Proactive disruption alerts: what could spoil a stop still ahead, found from what the trip already holds.

Checked when the forecast is refreshed and whenever the trip is opened (the page asks for them), for today and the
days ahead only. Three rules, each from stored data with its source shown:

* weather: an outdoor stop at a time with a 60%+ chance of rain (hourly forecast when there is one, else the day's),
  or in the midday heat (feels like 35 °C or more, visit between 11:00 and 16:00). Open-Meteo forecast, not an
  official warning;
* closed: a stop whose opening hours (OpenStreetMap) say it's closed at the planned time;
* impossible leg: the next stop starts before you can get there (route times, OSRM).

Each alert carries at most one suggested fix the traveller can apply with one tap: swap times with an indoor stop
that day (so the outdoor one moves to a dry or cool slot), move the stop to the driest window or to an hour it is
open, or re-time the day in order. Nothing changes until they confirm; the server re-checks the fix is still
suggested before applying it. No push notifications: alerts show in the app.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

from safarnama import stops, travel

RAIN_AT = 60  # % chance of rain at the visit hour
HOT_FEELS = 35  # °C, feels-like maximum
HOT_HOURS = (11 * 60, 16 * 60)


def _id(*parts: Any) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:10]  # noqa: S324 - an id, not security


def _span(a: dict[str, Any]) -> tuple[int, int]:
    start = travel.to_min(a.get("time", "09:00"))
    return start, start + int(a.get("duration_min") or 60)


def _rain_at(day: dict[str, Any], span: tuple[int, int]) -> int | None:
    """The highest chance of rain during [start, end): hourly when the forecast has it, else the day's."""
    hourly = {int(h): p for h, p in day.get("hourly_rain") or [] if p is not None}
    if hourly:
        hours = range(span[0] // 60, max(span[0] // 60 + 1, (span[1] + 59) // 60))
        seen = [hourly[h] for h in hours if h in hourly]
        return round(max(seen)) if seen else None
    w = day.get("weather") or {}
    return w.get("rain")


def _hot(day: dict[str, Any], span: tuple[int, int]) -> float | None:
    w = day.get("weather") or {}
    feels = w.get("feels_max") if w.get("feels_max") is not None else w.get("tmax")
    if feels is None or feels < HOT_FEELS:
        return None
    return feels if span[0] < HOT_HOURS[1] and span[1] > HOT_HOURS[0] else None


def _sight(a: dict[str, Any]) -> bool:
    return (
        a.get("kind") not in ("food", "transit") and not a.get("placeless") and not stops.placeless(a.get("name", ""))
    )


def _swap_for(day: dict[str, Any], out: dict[str, Any], bad: Any) -> dict[str, Any] | None:
    """An indoor stop the same day whose slot is fine for the outdoor one (dry, or outside the midday heat)."""
    for other in day.get("activities") or []:
        if other is out or other.get("kind") != "indoor" or not _sight(other) or other.get("pinned"):
            continue
        slot = (
            travel.to_min(other.get("time", "09:00")),
            travel.to_min(other.get("time", "09:00")) + int(out.get("duration_min") or 60),
        )
        if bad(slot):
            continue
        return {"kind": "swap", "a": out["id"], "b": other["id"], "a_time": other.get("time"), "b_time": out.get("time"),
                "text": f"Swap times with {other['name']}: {out['name']} at {other.get('time')}, "
                        f"{other['name']} at {out.get('time')}."}  # fmt: skip
    return None


def _open_slot(a: dict[str, Any], date: dt.date) -> str | None:
    """The first hour between 08:00 and 20:00 when the place is open for the whole visit."""
    dur = int(a.get("duration_min") or 60)
    for h in range(8, 21):
        start = dt.datetime.combine(date, dt.time(h))
        if travel.is_open(a.get("opening_hours"), start) and travel.is_open(
            a.get("opening_hours"), start + dt.timedelta(minutes=dur - 1)
        ):
            return f"{h:02d}:00"
    return None


def day_alerts(day: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    date = dt.date.fromisoformat(day["date"]) if day.get("date") else None
    acts = day.get("activities") or []
    window = day.get("best_window")
    for a in acts:
        if not _sight(a):
            continue
        span = _span(a)
        if a.get("kind") == "outdoor":
            rain = _rain_at(day, span)
            if rain is not None and rain >= RAIN_AT:
                fix = _swap_for(day, a, lambda s: (_rain_at(day, s) or 0) >= RAIN_AT)
                if fix is None and window and (window.get("rain") or 100) < RAIN_AT:
                    fix = {"kind": "retime", "activity": a["id"], "time": window["from"],
                           "text": f"Move {a['name']} to {window['from']}, the driest stretch that day "
                                   f"({window['rain']}% chance of rain)."}  # fmt: skip
                out.append({"type": "rain", "activity": a["id"], "day": day["day"],
                            "text": f"{rain}% chance of rain around {a.get('time')} at {a['name']} (outdoors).",
                            "source": "Open-Meteo forecast", "fix": fix or {"kind": "alternatives", "activity": a["id"],
                            "text": "See indoor places nearby instead."}})  # fmt: skip
                continue
            feels = _hot(day, span)
            if feels is not None:
                fix = _swap_for(day, a, lambda s: s[0] < HOT_HOURS[1] and s[1] > HOT_HOURS[0])
                out.append({"type": "heat", "activity": a["id"], "day": day["day"],
                            "text": f"Feels like {round(feels)}°C in the midday heat at {a['name']} ({a.get('time')}).",
                            "source": "Open-Meteo forecast", "fix": fix or {"kind": "alternatives", "activity": a["id"],
                            "text": "See shaded or indoor places nearby instead."}})  # fmt: skip
        if date and a.get("opening_hours"):
            start = dt.datetime.combine(date, dt.time(*map(int, a.get("time", "09:00").split(":"))))
            if travel.is_open(a["opening_hours"], start) is False:
                slot = _open_slot(a, date)
                out.append({"type": "closed", "activity": a["id"], "day": day["day"],
                            "text": f"{a['name']} looks closed at {a.get('time')} ({a['opening_hours']}).",
                            "source": "OpenStreetMap opening hours",
                            "fix": {"kind": "retime", "activity": a["id"], "time": slot,
                                    "text": f"Move {a['name']} to {slot}, when it's open."} if slot else None})  # fmt: skip
    for issue in day.get("issues") or []:
        if issue.get("type") == "overlap":
            out.append({"type": "leg", "activity": issue.get("activity_id"), "day": day["day"], "text": issue["text"],
                        "source": "Route times (OSRM)", "fix": {"kind": "optimise", "day": day["day"],
                        "text": "Re-time the day in order, with real travel times between stops."}})  # fmt: skip
    for x in out:
        x["id"] = _id(x["type"], x["day"], x.get("activity"), (x.get("fix") or {}).get("kind"),
                      (x.get("fix") or {}).get("time"), (x.get("fix") or {}).get("b"))  # fmt: skip
    return out


def disruptions(trip: dict[str, Any], today: dt.date) -> list[dict[str, Any]]:
    """Alerts for today and the days ahead (a trip with no dates is checked whole)."""
    return [x for d in trip.get("days") or [] if not d.get("date") or dt.date.fromisoformat(d["date"]) >= today
            for x in day_alerts(d)]  # fmt: skip
