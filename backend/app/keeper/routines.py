"""Daily check-ins: Tara asks whether you've eaten, nudges a brisk walk after the meal, and keeps an eye on steps.

Pure logic (no I/O), unit-tested directly. Tara can't know when you ate unless you tell it, so it asks:

  19:45  "Had dinner yet?"        → "Had it"  → a walk nudge 15 minutes later
                                   → "Not yet" → asked again 30 minutes later, at most twice in all
                                   → "Skip"    → no more dinner check-ins today
  20:30  steps below the goal      → "6,200 so far, 3,800 to go: about a 38-minute brisk walk"

Steps come from the phone (an iOS Shortcut reads Apple Health and posts the day's count; see docs/TARA_IPHONE.md).
The day's state is one small JSON blob in Keeper's meta table (key `routine:<local date>`).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
MEALS = ("lunch", "dinner")
STALE = dt.timedelta(hours=3)  # a check-in missed by more than this is dropped, not sent late
STEPS_PER_MIN = 100  # a brisk walk


class RoutineSettings(BaseModel):
    """The owner's daily check-ins (stored in Keeper's meta table)."""

    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    dinner: bool = True
    dinner_check: str = Field("19:45", pattern=_HHMM)
    lunch: bool = False
    lunch_check: str = Field("13:30", pattern=_HHMM)
    walk_after_min: int = Field(15, ge=0, le=120)
    walk_min: int = Field(15, ge=5, le=90)
    recheck_min: int = Field(30, ge=10, le=180)
    max_asks: int = Field(2, ge=1, le=4)
    step_goal: int = Field(10000, ge=1000, le=50000)
    step_check: str = Field("20:30", pattern=_HHMM)


@dataclass(frozen=True)
class Prompt:
    key: str  # what it's about: "dinner", "walk:dinner", "steps"
    title: str
    text: str
    buttons: tuple[str, ...] = ()  # check-in replies offered as one-tap actions ("done", "later", "skip")


def _at(day: dt.date, hhmm: str) -> dt.datetime:
    h, m = hhmm.split(":")
    return dt.datetime.combine(day, dt.time(int(h), int(m)))


def _parse(stamp: Any) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(stamp) if isinstance(stamp, str) else None
    except ValueError:
        return None


def _stamp(t: dt.datetime) -> str:
    return t.replace(second=0, microsecond=0).isoformat(timespec="minutes")


def meal_state(state: dict[str, Any], meal: str) -> dict[str, Any]:
    return state.setdefault("meals", {}).setdefault(meal, {"status": "pending", "asks": []})


def steps_left(state: dict[str, Any], s: RoutineSettings) -> int | None:
    steps = (state.get("steps") or {}).get("count")
    return None if steps is None else max(0, s.step_goal - int(steps))


def walk_hint(state: dict[str, Any], s: RoutineSettings) -> str:
    """'6,200 steps so far, 3,800 to go.' or '' when no count has come in today."""
    left = steps_left(state, s)
    if left is None:
        return ""
    count = int(state["steps"]["count"])
    if left == 0:
        return f"You're on {count:,} steps, goal done."
    minutes = max(5, round(left / STEPS_PER_MIN))
    return f"{count:,} steps so far, {left:,} to go: about {minutes} minutes of brisk walking."


def due(s: RoutineSettings, state: dict[str, Any], now: dt.datetime) -> list[Prompt]:
    """Check-ins to send right now (local time), in order. Marks nothing: call `mark_sent` for what was delivered."""
    if not s.enabled:
        return []
    out: list[Prompt] = []
    for meal, on, check in (("lunch", s.lunch, s.lunch_check), ("dinner", s.dinner, s.dinner_check)):
        if not on:
            continue
        m = meal_state(state, meal)
        start = _at(now.date(), check)
        if m["status"] == "pending" and start <= now < start + STALE and len(m["asks"]) < s.max_asks:
            last = _parse(m["asks"][-1]) if m["asks"] else None
            if last is None or now >= last + dt.timedelta(minutes=s.recheck_min):
                again = " (just checking again)" if last else ""
                out.append(Prompt(meal, f"Had {meal} yet?{again}",
                                  f"Tell me when you've eaten and I'll nudge a {s.walk_min}-minute brisk walk after.",
                                  ("done", "later", "skip")))  # fmt: skip
        ate = _parse(m.get("done_at"))
        walk = state.setdefault("walks", {}).setdefault(meal, {})
        if m["status"] == "done" and ate and not walk.get("sent") and not walk.get("done"):
            at = ate + dt.timedelta(minutes=s.walk_after_min)
            if at <= now < at + STALE:
                hint = walk_hint(state, s)
                out.append(Prompt(f"walk:{meal}", f"Time for a {s.walk_min}-minute brisk walk",
                                  " ".join(filter(None, [f"It's been {s.walk_after_min} minutes since {meal}.", hint])),
                                  ("walked",)))  # fmt: skip
    left = steps_left(state, s)
    start = _at(now.date(), s.step_check)
    if left and not state.get("steps_nudged") and start <= now < start + STALE:
        out.append(Prompt("steps", "Steps check", walk_hint(state, s)))
    return out


def mark_sent(state: dict[str, Any], p: Prompt, now: dt.datetime) -> dict[str, Any]:
    if p.key in MEALS:
        meal_state(state, p.key)["asks"].append(_stamp(now))
    elif p.key.startswith("walk:"):
        state.setdefault("walks", {}).setdefault(p.key[5:], {})["sent"] = _stamp(now)
    elif p.key == "steps":
        state["steps_nudged"] = True
    return state


# ── what the user says back ─────────────────────────────────────────────────
_MEAL = r"(lunch|dinner|supper)"
_DONE = re.compile(
    rf"\b(?:had|ate|eaten|finished|done with|completed|over with)\b[^.?!]{{0,20}}\b{_MEAL}\b"
    rf"|\b{_MEAL}\b[^.?!]{{0,12}}\b(?:done|finished|over)\b",
    re.I,
)
_SKIP = re.compile(rf"\b(?:skip(?:ping)?|no|not having|won't have|will not have)\b[^.?!]{{0,12}}\b{_MEAL}\b", re.I)
_NOT_YET = re.compile(
    rf"^\W*(?:not yet|nope|no,? not yet|later|haven'?t(?: eaten)?(?: yet)?)\b"
    rf"|\bnot (?:had|eaten)\b[^.?!]{{0,12}}{_MEAL}?",
    re.I,
)
_WALKED = re.compile(
    r"\b(?:walked|went for (?:a|my) walk|(?:done with|finished) (?:the|my) walk|walk (?:is )?done)\b", re.I
)
_STEPS_SET = re.compile(r"\b(\d{1,2}[,.]?\d{3}|\d{3,5})\s*steps\b", re.I)
_STEPS_ASK = re.compile(r"\b(?:how many|my) steps\b|\bsteps (?:today|so far|count)\b", re.I)


@dataclass(frozen=True)
class Intent:
    kind: str  # meal_done | meal_later | meal_skip | walked | steps_set | steps_ask
    meal: str | None = None
    steps: int | None = None


def _meal(word: str | None, now: dt.datetime) -> str:
    if word:
        return "dinner" if word.lower() == "supper" else word.lower()
    return "lunch" if now.hour < 17 else "dinner"


def _pending_meal(state: dict[str, Any]) -> str | None:
    """The meal Tara last asked about and is still waiting on (so a bare "not yet" has a meaning)."""
    asked = [(m["asks"][-1], name) for name, m in (state.get("meals") or {}).items()
             if m.get("status") == "pending" and m.get("asks")]  # fmt: skip
    return max(asked)[1] if asked else None


def understand(text: str, state: dict[str, Any], now: dt.datetime) -> Intent | None:
    """A check-in reply, or None for anything else (which goes to Tara's normal assistant)."""
    t = text.strip()
    if m := _SKIP.search(t):
        return Intent("meal_skip", _meal(m.group(1), now))
    if m := _DONE.search(t):
        return Intent("meal_done", _meal(m.group(1) or m.group(2), now))
    if _WALKED.search(t):
        return Intent("walked")
    if m := _STEPS_SET.search(t):
        if re.search(r"\b(?:i(?:'ve| have)?|did|done|walked|at|on|so far)\b", t, re.I):
            return Intent("steps_set", steps=int(re.sub(r"\D", "", m.group(1))))
    if _STEPS_ASK.search(t):
        return Intent("steps_ask")
    if (meal := _pending_meal(state)) and _NOT_YET.search(t):
        return Intent("meal_later", meal)
    return None


def apply(intent: Intent, s: RoutineSettings, state: dict[str, Any], now: dt.datetime) -> str:
    """Update the day's state for a check-in reply; returns what Tara says back."""
    if intent.kind == "meal_done":
        m = meal_state(state, intent.meal or "dinner")
        m.update(status="done", done_at=_stamp(now))
        state.setdefault("walks", {})[intent.meal or "dinner"] = {}
        if not s.enabled:
            return f"Noted, {intent.meal} done."
        walk_at = (now + dt.timedelta(minutes=s.walk_after_min)).strftime("%H:%M")
        return f"Noted, {intent.meal} done. I'll nudge you for a {s.walk_min}-minute brisk walk at {walk_at}."
    if intent.kind == "meal_later":
        m = meal_state(state, intent.meal or "dinner")
        back = (now + dt.timedelta(minutes=s.recheck_min)).strftime("%H:%M")
        if len(m["asks"]) >= s.max_asks:
            return f"Okay. Just tell me \"I had {intent.meal}\" when you've eaten and I'll plan the walk."
        m["asks"].append(_stamp(now))  # the "not yet" resets the clock for the next ask
        return f"Okay, I'll check again around {back}."
    if intent.kind == "meal_skip":
        meal_state(state, intent.meal or "dinner")["status"] = "skipped"
        return f"Got it, no {intent.meal} check-ins today."
    if intent.kind == "walked":
        for walk in (state.get("walks") or {}).values():
            walk["done"] = _stamp(now)
        state.setdefault("walks", {}).setdefault("any", {})["done"] = _stamp(now)
        hint = walk_hint(state, s)
        return " ".join(filter(None, ["Nice work, walk logged.", hint]))
    if intent.kind == "steps_set":
        record_steps(state, intent.steps or 0, now)
        return walk_hint(state, s)
    if intent.kind == "steps_ask":
        return walk_hint(state, s) or (
            "I don't have today's steps yet. Run the \"Tara steps\" shortcut, "
            'or just tell me, like "I\'m at 6000 steps".'
        )
    return ""


def record_steps(state: dict[str, Any], count: int, now: dt.datetime) -> dict[str, Any]:
    state["steps"] = {"count": max(0, min(200_000, int(count))), "at": _stamp(now)}
    return state
