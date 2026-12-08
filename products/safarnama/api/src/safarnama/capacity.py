"""Shared AI capacity: how many trips may start planning right now, counted across every copy of the server.

Without a paid model, Safarnaama runs on a free AI tier with a fixed token budget per minute and per day for the
whole site. One trip (the plan, then its guide) uses about 7,000 tokens (measured in the plan evaluation), so a burst
of visitors would otherwise start plans that then fail halfway. Each start is written to the shared database (Postgres in production, so every serverless instance sees the
same count) and checked before any model call:

* site-wide: at most `per_minute[kind]` starts in any rolling minute; the next caller is told how many seconds to wait;
* per traveller: at most `per_person_day` plans in 24 hours, so one person can't use up everyone's share.

The per-minute limits are sized for Groq's free tier (about 8,000 tokens a minute on the larger models; the model
router itself reads the real limits from Groq's response headers). When the site runs Safarnaama on a paid
model (the control room's switch, within its budget) `relaxed()` says so and the paid limits apply; on a paid Groq plan
the owner raises them with SAFARNAAMA_PLANS_PER_MINUTE and SAFARNAAMA_GUIDES_PER_MINUTE. The per-person daily limit
always holds.

Only the kind, the time and a shortened hash of the caller are stored; never the prompt. Entries older than two days
are pruned. The check is deliberately soft: two instances checking at the same moment can both pass, and if the
database can't be read the request goes ahead (the per-IP rate limit still applies).
"""

from __future__ import annotations

import logging
import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from appcore.docstore import DocStore, new_id

logger = logging.getLogger(__name__)

COLLECTION = "ai_capacity"
WINDOW_S = 60
DAY_S = 86_400


class Busy(Exception):
    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Capacity:
    store: DocStore
    per_minute: dict[str, int] = field(default_factory=lambda: {"plan": 3, "guide": 4})
    per_person_day: int = 10
    clock: Callable[[], float] = time.time
    relaxed: Callable[[], bool] | None = None  # True while a paid model serves Safarnaama (see the module doc)
    paid_per_minute: dict[str, int] = field(default_factory=lambda: {"plan": 30, "guide": 30})

    def __post_init__(self) -> None:
        for kind, var in (("plan", "SAFARNAAMA_PLANS_PER_MINUTE"), ("guide", "SAFARNAAMA_GUIDES_PER_MINUTE")):
            raw = os.environ.get(var, "").strip()
            if raw.isdigit() and int(raw) > 0:
                self.per_minute = {**self.per_minute, kind: int(raw)}

    def _paid(self) -> bool:
        try:
            return bool(self.relaxed and self.relaxed())
        except Exception:  # noqa: BLE001 - can't tell: the free tier's limits are the safe side
            return False

    def _limit(self, kind: str, paid: bool | None = None) -> int:
        paid = self._paid() if paid is None else paid
        return (self.paid_per_minute if paid else self.per_minute).get(kind, 3)

    def take(self, kind: str, who: str | None) -> None:
        """Count one start of `kind` for `who`, or raise Busy with how long to wait."""
        now = self.clock()
        try:
            recent = [
                d
                for d in self.store.list(COLLECTION, parent=kind, limit=500)
                if isinstance(d.get("t"), int | float) and now - d["t"] < DAY_S
            ]
        except Exception:  # noqa: BLE001 - capacity is a courtesy; the request still has the per-IP limit
            logger.warning("capacity: couldn't read the shared count; letting the request through")
            return
        me = (who or "")[:16]
        paid = self._paid()
        shared = (
            "the AI capacity is shared by everyone" if paid else "this demo runs on a free AI tier shared by everyone"
        )
        if kind == "plan" and me and sum(1 for d in recent if d.get("who") == me) >= self.per_person_day:
            raise Busy(
                f"You've planned a lot of trips today, and {shared}. "
                "Please come back tomorrow, or open one of the example trips.",
                retry_after=DAY_S,
            )
        in_window = sorted(d["t"] for d in recent if now - d["t"] < WINDOW_S)
        limit = self._limit(kind, paid)
        if len(in_window) >= limit:
            wait = max(1, int(in_window[-limit] + WINDOW_S - now) + 1)
            raise Busy(
                "Lots of people are planning trips right now"
                + ("" if paid else ", and this demo runs on a free AI tier")
                + ". "
                f"Yours can start in about {wait} seconds.",
                retry_after=wait,
            )
        try:
            self.store.put(COLLECTION, {"t": now, "who": me}, id=new_id(), parent=kind)
            if random.random() < 0.05:  # noqa: S311 - not security: just spreads the cleanup over requests
                cutoff = (datetime.now(UTC) - timedelta(days=2)).isoformat()
                self.store.prune(COLLECTION, cutoff)
        except Exception:  # noqa: BLE001
            logger.warning("capacity: couldn't record a start")
