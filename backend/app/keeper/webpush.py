"""Tara's own notifications on the phone (Web Push): free, no app store, and they show Tara's name and icon.

iPhone: open Tara in Safari → Share → Add to Home Screen, open it from there, and allow notifications (iOS 16.4+).
Android: the Tara app (a Trusted Web Activity, see android/README.md) or Chrome.

The browser gives Tara a subscription (an endpoint plus keys); the backend signs each push with its VAPID key and
sends it to that endpoint. Subscriptions live in Keeper's meta table, the site owner's only.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)
MAX_DEVICES = 6
META_KEY = "webpush_subs"


class SubscriptionKeys(BaseModel):
    model_config = ConfigDict(extra="ignore")
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class Subscription(BaseModel):
    model_config = ConfigDict(extra="ignore")
    endpoint: str = Field(min_length=20, max_length=1000, pattern=r"^https://")
    keys: SubscriptionKeys


class Gone(Exception):
    """The browser dropped this subscription (app removed, permission revoked): forget it."""


def load(raw: str | None) -> list[Subscription]:
    try:
        return [Subscription.model_validate(s) for s in json.loads(raw or "[]")]
    except ValueError:
        return []


def dump(subs: list[Subscription]) -> str:
    return json.dumps([s.model_dump() for s in subs[-MAX_DEVICES:]])


def add(subs: list[Subscription], sub: Subscription) -> list[Subscription]:
    return [s for s in subs if s.endpoint != sub.endpoint] + [sub]


def payload(title: str, body: str, *, url: str = "/keeper", links: list[tuple[str, str]] | None = None,
            tag: str | None = None, urgent: bool = False) -> dict[str, Any]:  # fmt: skip
    """What the service worker (frontend/public/sw.js) shows. Buttons appear on Android; iPhone opens Tara on tap."""
    actions = [{"action": f"a{i}", "title": label} for i, (label, _) in enumerate((links or [])[:2])]
    return {
        "title": title,
        "body": body,
        "url": url,
        "tag": tag,
        "urgent": urgent,
        "actions": actions,
        "links": {f"a{i}": link for i, (_, link) in enumerate((links or [])[:2])},
    }


def _send_sync(sub: Subscription, data: dict[str, Any], private_key: str, subject: str) -> None:
    from pywebpush import WebPushException, webpush  # imported lazily: only needed when push is configured

    try:
        webpush(
            subscription_info=sub.model_dump(),
            data=json.dumps(data),
            vapid_private_key=private_key,
            vapid_claims={"sub": subject},
            ttl=3 * 3600,
            headers={"Urgency": "high" if data.get("urgent") else "normal"},
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in (404, 410):
            raise Gone from exc
        raise


async def send(sub: Subscription, data: dict[str, Any], private_key: str, subject: str) -> None:
    await asyncio.to_thread(_send_sync, sub, data, private_key, subject)
