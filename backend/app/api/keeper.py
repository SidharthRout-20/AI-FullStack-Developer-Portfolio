"""Keeper API: capture in natural language, manage entries, photos, agenda and the daily brief."""

from __future__ import annotations

import asyncio
import base64
import binascii
import datetime as dt
import html
import json
import re
import secrets
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.identity import account, browser, tenant
from app.keeper import reminders, routines, schedule, webpush
from app.keeper.models import KINDS, AgendaItem, Entry, EntryIn, EntryPatch, ScanResult
from app.keeper.reminders import ReminderSettings
from app.keeper.routines import RoutineSettings
from app.keeper.service import KeeperService
from app.keeper.store import OWNER
from appcore.guardrails import normalize
from appcore.llm.chat import user_facing_error
from appcore.security import limiter, rate_limit_value


def get_keeper(request: Request) -> KeeperService:
    return request.app.state.keeper


def require_keeper_key(request: Request, x_keeper_key: Annotated[str | None, Header()] = None) -> None:
    """Optional shared secret (constant-time compare). Unset → open, for local use."""
    key = get_keeper(request).settings.keeper_access_key
    if key is None or not key.get_secret_value():
        return
    if not x_keeper_key or not secrets.compare_digest(x_keeper_key, key.get_secret_value()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Keeper access key required.")


def local_now(request: Request, x_tz_offset: Annotated[int | None, Header()] = None) -> dt.datetime:
    """The browser sends `Date#getTimezoneOffset()`; remembered for the background daily brief."""
    offset = max(-840, min(840, x_tz_offset or 0))
    if x_tz_offset is not None:
        store = get_keeper(request).store
        if store.get_meta("tz_offset") != str(offset):
            store.set_meta("tz_offset", str(offset))
    return schedule.local_now(offset)


async def scope(who: Annotated[str, Depends(tenant)]) -> None:
    """Every Tara request reads and writes only the caller's own things (app.identity, app.keeper.store.OWNER)."""
    OWNER.set(who)


def owner_only() -> None:
    """Phone pushes (ntfy / Telegram) are the site owner's; others get their reminders inside Tara."""
    if OWNER.get() != "owner":
        raise HTTPException(
            403, "Phone reminders are for the site owner for now. Your reminders still show here in Tara."
        )


router = APIRouter(prefix="/api/keeper", dependencies=[Depends(require_keeper_key), Depends(scope)], tags=["keeper"])
Keeper = Annotated[KeeperService, Depends(get_keeper)]
Now = Annotated[dt.datetime, Depends(local_now)]


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    text: str = Field(max_length=700)


class AssistantPrefs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field("", max_length=40)
    tone: Literal["warm", "professional", "cheerful"] = "warm"
    length: Literal["short", "detailed"] = "short"
    city: str = Field("", max_length=80)  # home city, for weather when location isn't shared
    lang: str = Field("", max_length=12)  # e.g. en-IN, for regional news


class CommandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=600)
    history: list[Turn] = Field(default_factory=list, max_length=8)  # recent turns, for follow-ups
    prefs: AssistantPrefs | None = None  # how the user has set Tara up (kept on their device)
    # Who should answer this question (app.keeper.personas); "auto" or none → Tara's router picks.
    persona: str | None = Field(None, max_length=20, pattern=r"^[a-z]+$")
    photo_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class TraceStep(BaseModel):
    node: str
    ms: int
    detail: str


class CommandOut(BaseModel):
    reply: str
    action: str
    kind: str | None
    routed_by: Literal["llm", "rules"]
    entries: list[Entry]
    trace: list[TraceStep]
    brief: dict[str, Any] | None = None
    card: dict[str, Any] | None = None  # a look-up to show (weather, news, a fact, a rate, the time)
    client_action: dict[str, Any] | None = None  # something for the device to do (open, call, timer…)
    emotion: str | None = None  # how the user seemed to feel; the reply adapted to it
    persona: str | None = None  # who answered (app.keeper.personas); None for saves, finds and device actions


class PhotoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image: str = Field(min_length=32, max_length=3_000_000, description="data: URL or raw base64")


class ScanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    hint: Literal["auto", "expiry", "appliance", "pantry", "bill", "stash"] = "auto"


class StatusOut(BaseModel):
    llm_provider: str
    vision: bool
    telegram: bool
    protected: bool
    counts: dict[str, int]


class BriefOut(BaseModel):
    text: str
    source: Literal["llm", "template"]
    agenda: list[AgendaItem]


@router.get("/status", response_model=StatusOut)
async def keeper_status(keeper: Keeper) -> dict[str, Any]:
    key = keeper.settings.keeper_access_key
    return {
        "llm_provider": keeper.settings.llm_provider,
        "vision": await asyncio.to_thread(lambda: keeper.vision_ready),
        "telegram": keeper.telegram_ready,
        "protected": bool(key and key.get_secret_value()),
        "counts": keeper.store.counts(),
    }


@router.post("/command", response_model=CommandOut)
@limiter.limit(rate_limit_value)
async def command(request: Request, body: CommandIn, keeper: Keeper, now: Now) -> dict[str, Any]:
    if body.photo_id and keeper.store.photo(body.photo_id) is None:
        raise HTTPException(404, "Photo not found.")
    if OWNER.get() == "owner" and not body.photo_id and (said := keeper.checkin(body.text, now)):
        return _checkin_out(said)  # "had dinner", "not yet", "walked": the daily check-ins (app.keeper.routines)
    history = [t.model_dump() for t in body.history]
    prefs = body.prefs.model_dump() if body.prefs else None
    state = await keeper.agent.run(
        normalize(body.text), now, body.photo_id, body.lat, body.lng, history, prefs, persona=body.persona
    )
    cmd = state["command"]
    out: dict[str, Any] = {
        "reply": state["reply"],
        "action": cmd.action,
        "kind": cmd.kind,
        "routed_by": state["routed_by"],
        "entries": state.get("entries", []),
        "trace": state["trace"],
        "card": state.get("card"),
        "client_action": state.get("client_action"),
        "emotion": cmd.emotion,
        "persona": state.get("persona"),
    }
    if cmd.action == "brief":
        brief = await keeper.brief(now)
        out["brief"] = brief
        out["reply"] = brief["text"]
    return out


def _checkin_out(reply: str) -> dict[str, Any]:
    return {"reply": reply, "action": "checkin", "kind": None, "routed_by": "rules", "entries": [],
            "trace": [{"node": "checkin", "ms": 0, "detail": "daily check-in reply"}]}  # fmt: skip


@router.get("/entries", response_model=list[Entry])
def list_entries(keeper: Keeper, kind: Annotated[str | None, Query(max_length=20)] = None,
                 include_done: bool = False) -> list[Entry]:  # fmt: skip
    if kind and kind not in KINDS:
        raise HTTPException(422, f"kind must be one of {', '.join(KINDS)}")
    return keeper.store.list(kind, include_done=include_done)


@router.post("/entries", response_model=Entry, status_code=201)
def create_entry(body: EntryIn, keeper: Keeper, now: Now) -> Entry:
    data = dict(body.data)
    if body.kind == "occasion" and body.due:  # store month/day so it repeats yearly
        data |= {"month": body.due.month, "day": body.due.day}
        body = body.model_copy(
            update={"due": schedule.next_yearly(body.due.month, body.due.day, now.date()), "data": data}
        )
    if body.kind == "pantry":
        body = body.model_copy(update={"data": {"state": "need", **data}})
    return keeper.store.add(body)


def _entry_or_404(keeper: KeeperService, entry_id: str) -> Entry:
    if len(entry_id) > 40 or (entry := keeper.store.get(entry_id)) is None:
        raise HTTPException(404, "Entry not found.")
    return entry


@router.patch("/entries/{entry_id}", response_model=Entry)
def patch_entry(entry_id: str, body: EntryPatch, keeper: Keeper) -> Entry:
    entry = _entry_or_404(keeper, entry_id)
    changes = body.model_dump(exclude_unset=True)
    if "data" in changes and changes["data"] is not None:
        changes["data"] = {**entry.data, **changes["data"]}
    return keeper.store.update(entry_id, changes)  # type: ignore[return-value]


@router.post("/entries/{entry_id}/done", response_model=Entry)
def complete_entry(entry_id: str, keeper: Keeper, now: Now) -> Entry:
    _entry_or_404(keeper, entry_id)
    return keeper.complete(entry_id)  # type: ignore[return-value]


@router.post("/entries/{entry_id}/used", response_model=Entry)
def mark_used(entry_id: str, keeper: Keeper, now: Now) -> Entry:
    """Subscriptions: 'I used this today' resets the unused-subscription nudge."""
    entry = _entry_or_404(keeper, entry_id)
    return keeper.store.update(entry_id, {"data": {**entry.data, "last_used": now.date().isoformat()}})  # type: ignore[return-value]


@router.delete("/entries/{entry_id}", status_code=204)
def delete_entry(entry_id: str, keeper: Keeper) -> None:
    _entry_or_404(keeper, entry_id)
    keeper.store.delete(entry_id)


@router.get("/agenda", response_model=list[AgendaItem])
def get_agenda(keeper: Keeper, now: Now) -> list[AgendaItem]:
    return keeper.agenda(now)


@router.get("/glance")
@limiter.limit("30/minute")
async def glance(
    request: Request,
    keeper: Keeper,
    city: Annotated[str, Query(max_length=80)] = "",
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> dict[str, Any]:
    """The home screen's weather glance: a direct look-up, no model call. Empty when there's no place to use."""
    if not city.strip() and (lat is None or lng is None):
        return {"weather": None}
    try:
        res = await keeper.agent.tools.weather({"place": city}, lat, lng, "")
    except Exception:  # noqa: BLE001 - the glance is optional; the assistant still works without it
        return {"weather": None}
    return {"weather": res["card"]}


@router.get("/brief", response_model=BriefOut)
@limiter.limit(rate_limit_value)
async def get_brief(request: Request, keeper: Keeper, now: Now) -> dict[str, Any]:
    return await keeper.brief(now)


@router.post("/brief/telegram", status_code=202, dependencies=[Depends(owner_only)])
@limiter.limit("5/minute")
async def send_brief(request: Request, keeper: Keeper, now: Now) -> dict[str, str]:
    if not keeper.telegram_ready:
        raise HTTPException(404, "Telegram delivery is not configured.")
    brief = await keeper.brief(now)
    try:
        await keeper.send_telegram(brief["text"])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, "Telegram rejected the message. Check the bot token and chat id.") from exc
    return {"status": "sent"}


# ── Photos ────────────────────────────────────────────────────────────────
class AudioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio: str = Field(max_length=4_000_000)  # base64 (≈3 MB of audio: a spoken command, not a recording)
    mime: str = Field("audio/webm", pattern=r"^audio/[\w.+-]+(;.*)?$")


AUDIO_EXT = {"webm": "webm", "ogg": "ogg", "mp4": "m4a", "mpeg": "mp3", "wav": "wav", "x-m4a": "m4a", "aac": "m4a"}


@router.post("/transcribe")
@limiter.limit("20/minute")
async def transcribe(request: Request, body: AudioIn, keeper: Keeper) -> dict[str, str]:
    """Speech to text for browsers without built-in voice recognition (Groq Whisper). Audio is not stored."""
    raw = body.audio.split(",", 1)[1] if body.audio.startswith("data:") else body.audio
    try:
        blob = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "Audio must be base64 encoded.") from exc
    if not blob:
        raise HTTPException(422, "No audio received.")
    ext = AUDIO_EXT.get(body.mime.split(";")[0].split("/")[1], "webm")
    try:
        text = await keeper.transcribe(blob, f"command.{ext}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, user_facing_error(exc)) from None
    return {"text": text.strip()[:600]}


@router.post("/photos", status_code=201)
@limiter.limit(rate_limit_value)
def upload_photo(request: Request, body: PhotoIn, keeper: Keeper) -> dict[str, str]:
    raw = body.image.split(",", 1)[1] if body.image.startswith("data:") else body.image
    try:
        blob = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "Image must be base64 encoded.") from exc
    if len(blob) > keeper.settings.keeper_photo_max_kb * 1024:
        raise HTTPException(413, f"Photo is larger than {keeper.settings.keeper_photo_max_kb} KB.")
    try:
        return {"photo_id": keeper.store.save_photo(blob)}
    except ValueError as exc:  # not a JPEG / PNG / WebP (checked by magic bytes, not the file name)
        raise HTTPException(415, str(exc)) from exc


@router.get("/photos/{photo_id}")
def get_photo(photo_id: str, keeper: Keeper) -> Response:
    found = keeper.store.photo(photo_id)
    if found is None:
        raise HTTPException(404, "Photo not found.")
    return Response(found[0], media_type=found[1], headers={"Cache-Control": "private, max-age=86400"})


@router.post("/scan", response_model=ScanResult)
@limiter.limit(rate_limit_value)
async def scan_photo(request: Request, body: ScanIn, keeper: Keeper, now: Now) -> ScanResult:
    try:
        return await keeper.scan(body.photo_id, body.hint, now.date())
    except FileNotFoundError as exc:
        raise HTTPException(404, "Photo not found.") from exc
    except Exception as exc:  # noqa: BLE001
        message = user_facing_error(exc) or "Couldn't read the photo right now. You can still fill the details in."
        raise HTTPException(503, message) from exc


# ── Reminders ─────────────────────────────────────────────────────────────
class AlertOut(BaseModel):
    key: str
    entry_id: str
    title: str
    label: str
    at: dt.datetime
    urgent: bool
    quiet: bool


class AckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=120)


class SnoozeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: int = Field(10, ge=1, le=1440)
    key: str | None = Field(None, max_length=120)


class ReminderSettingsOut(ReminderSettings):
    telegram_configured: bool
    cron_configured: bool
    last_tick: str | None = None  # when the scheduler last checked for due reminders (UTC, ISO); None = never


def _settings_out(keeper: KeeperService) -> dict[str, Any]:
    secret = keeper.settings.cron_secret
    return {
        **keeper.reminder_settings().model_dump(),
        "telegram_configured": keeper.telegram_ready,
        "cron_configured": bool(secret and secret.get_secret_value()) or keeper.settings.background_jobs,
        "last_tick": keeper.store.get_meta("last_tick"),
    }


@router.get("/reminders/settings", response_model=ReminderSettingsOut)
def get_reminder_settings(keeper: Keeper) -> dict[str, Any]:
    return _settings_out(keeper)


@router.put("/reminders/settings", response_model=ReminderSettingsOut, dependencies=[Depends(owner_only)])
def put_reminder_settings(body: ReminderSettings, keeper: Keeper) -> dict[str, Any]:
    keeper.save_reminder_settings(body)
    return _settings_out(keeper)


@router.post("/reminders/test", dependencies=[Depends(owner_only)])
@limiter.limit("5/minute")
async def test_reminder(request: Request, keeper: Keeper) -> dict[str, list[str]]:
    sent = await keeper.test_channels(keeper.reminder_settings())
    if not sent:
        raise HTTPException(422, "No phone channel accepted the test. Set an ntfy topic (or configure Telegram).")
    return {"sent": sent}


@router.post("/claim")
def claim(
    request: Request,
    keeper: Keeper,
    authorization: Annotated[str | None, Header()] = None,
    x_visitor: Annotated[str | None, Header()] = None,
) -> dict[str, int]:
    """Just signed in: move what this browser saved into the account (so it follows you to every device)."""
    to = account(request, authorization)
    if not to:
        raise HTTPException(401, "Sign in first.")
    return {"moved": keeper.store.claim(browser(x_visitor) or "", to)}


@router.get("/reminders/due", response_model=list[AlertOut])
def due_reminders(keeper: Keeper, now: Now) -> list[dict[str, Any]]:
    """Alerts due right now (the open app chimes / reads them aloud)."""
    quiet = reminders.in_quiet_hours(now, keeper.reminder_settings())
    return [
        {
            "key": a.key,
            "entry_id": a.entry.id,
            "title": a.entry.title,
            "label": a.label,
            "at": a.at.replace(tzinfo=dt.UTC),  # explicit UTC so browsers show the right local time
            "urgent": a.urgent,
            "quiet": quiet,
        }  # fmt: skip
        for a in keeper.due_alerts()
    ]


@router.post("/entries/{entry_id}/ack", response_model=Entry)
def ack_reminder(entry_id: str, body: AckIn, keeper: Keeper) -> Entry:
    _entry_or_404(keeper, entry_id)
    return keeper.ack(entry_id, body.key)  # type: ignore[return-value]


@router.post("/entries/{entry_id}/snooze", response_model=Entry)
def snooze_reminder(entry_id: str, body: SnoozeIn, keeper: Keeper) -> Entry:
    _entry_or_404(keeper, entry_id)
    return keeper.snooze(entry_id, body.minutes, body.key)  # type: ignore[return-value]


# One-tap actions from phone notifications: authorised by the signed token itself, not the Keeper access key.
actions_router = APIRouter(prefix="/api/keeper", tags=["keeper"])

_ACT_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Keeper</title><body style="font:16px system-ui;display:grid;place-items:center;min-height:90vh;margin:0">
<p>{message}</p></body>"""


@actions_router.api_route("/act", methods=["GET", "POST"])
@limiter.limit("30/minute")
def act(
    request: Request,
    a: Annotated[Literal["done", "snooze", "ack"], Query()],
    t: Annotated[str, Query(min_length=10, max_length=400)],
) -> Response:
    entry = get_keeper(request).act(t, a)
    if entry is None:
        message, code = "This link has expired or is invalid.", 410
    else:
        message = {"done": f"Done: {entry.title}.", "snooze": f"Snoozed for 10 minutes: {entry.title}.",
                   "ack": f"Got it: {entry.title}."}[a]  # fmt: skip
        code = 200
    if request.method == "POST":  # ntfy action buttons
        return Response(f'{{"message": "{message}"}}', status_code=code, media_type="application/json")
    return Response(_ACT_PAGE.format(message=html.escape(message)), status_code=code, media_type="text/html")


@actions_router.api_route("/checkin", methods=["GET", "POST"])
@limiter.limit("30/minute")
def checkin_act(
    request: Request,
    a: Annotated[Literal["done", "later", "skip", "walked"], Query()],
    t: Annotated[str, Query(min_length=10, max_length=400)],
) -> Response:
    """One-tap replies on a check-in notification ("Had it", "Not yet", "Skip today", "Walked")."""
    reply = get_keeper(request).checkin_act(t, a)
    message, code = (reply, 200) if reply else ("This link has expired or is invalid.", 410)
    if request.method == "POST":  # ntfy action buttons and Tara's own notification buttons
        return Response(json.dumps({"message": message}), status_code=code, media_type="application/json")
    return Response(_ACT_PAGE.format(message=html.escape(message)), status_code=code, media_type="text/html")


# ── Siri, the Shortcuts app and Tara's own notifications (owner only) ────────────────────────────────────────────
# "Hey Siri, Tara" runs an iOS Shortcut that sends what you said here and speaks the answer (docs/TARA_IPHONE.md).
GOODBYE = re.compile(
    r"^\s*(stop|cancel|never ?mind|nothing|no(pe)?|no thanks?( you)?|that'?s (all|it)( for now)?|"
    r"(ok(ay)?,? )?thanks?( you)?(,? that'?s (all|it))?|bye|goodbye|good night|see you|i'?m done)[.!\s]*$",
    re.I,
)
SIRI_HISTORY_TTL = dt.timedelta(minutes=10)  # follow-ups within this window keep the conversation's context


class SiriIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: str = Field("", max_length=600)
    steps: int | None = Field(None, ge=0, le=200_000)  # today's count, if the Shortcut read it from Apple Health


class SiriOut(BaseModel):
    speak: str
    listen: bool  # keep the conversation going (the Shortcut asks for the next thing)
    open_url: str = ""  # tel:, sms:, mailto: or https: for the phone to open
    timer_minutes: int = 0  # start a timer on the phone (Shortcuts "Start Timer")
    then: Literal["listen", "stop"] = "stop"  # `listen` as text: simpler to test in a Shortcut's If block


def _siri_history(keeper: KeeperService, now: dt.datetime) -> list[dict[str, str]]:
    try:
        saved = json.loads(keeper.store.get_meta("siri_history") or "{}")
        at = dt.datetime.fromisoformat(saved.get("at", ""))
    except ValueError:
        return []
    return saved.get("turns", [])[-8:] if now - at <= SIRI_HISTORY_TTL else []


def _save_siri_history(keeper: KeeperService, now: dt.datetime, turns: list[dict[str, str]]) -> None:
    keeper.store.set_meta("siri_history", json.dumps({"at": now.isoformat(), "turns": turns[-8:]}))


@router.post("/siri", response_model=SiriOut, dependencies=[Depends(owner_only)])
@limiter.limit("30/minute")
async def siri(request: Request, body: SiriIn, keeper: Keeper) -> dict[str, Any]:
    out = await _siri(body, keeper)
    return {**out, "then": "listen" if out.get("listen") else "stop"}


async def _siri(body: SiriIn, keeper: KeeperService) -> dict[str, Any]:
    now = schedule.local_now(keeper.offset())  # the phone's Shortcut sends no offset: use the one Tara last saw
    if body.steps is not None:
        keeper.record_steps(body.steps, now)
    text = normalize(body.text).strip()
    if not text:
        return {"speak": "I'm listening. What do you need?", "listen": True}
    if GOODBYE.match(text):
        _save_siri_history(keeper, now, [])
        return {"speak": "Okay. I'm here when you need me.", "listen": False}
    history = _siri_history(keeper, now)
    out: dict[str, Any] = {"listen": True}
    if said := keeper.checkin(text, now):
        out["speak"] = said
    else:
        state = await keeper.agent.run(text, now, None, None, None, history, None)
        out["speak"] = state["reply"]
        if state["command"].action == "brief":
            out["speak"] = (await keeper.brief(now))["text"]
        action = state.get("client_action") or {}
        if action.get("type") == "timer":
            out["timer_minutes"] = max(1, round(int(action.get("seconds") or 60) / 60))
        elif isinstance(action.get("url"), str):
            url = action["url"]
            if url.startswith("/"):  # this site's own pages
                url = f"{keeper.settings.site_url.rstrip('/')}{url}" if keeper.settings.site_url else ""
            if url:
                out["open_url"] = url
                out["listen"] = False  # the phone is about to switch apps
    _save_siri_history(keeper, now, [*history, {"role": "user", "text": text[:700]},
                                     {"role": "assistant", "text": out["speak"][:700]}])  # fmt: skip
    return out


class StepsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: int = Field(ge=0, le=200_000)


@router.post("/health/steps", dependencies=[Depends(owner_only)])
def post_steps(body: StepsIn, keeper: Keeper) -> dict[str, Any]:
    """Today's step count from the phone (an iOS Shortcut reading Apple Health; see docs/TARA_IPHONE.md)."""
    now = schedule.local_now(keeper.offset())
    hint = keeper.record_steps(body.steps, now)
    return {"steps": body.steps, "goal": keeper.routine_settings().step_goal, "message": hint}


@router.get("/routines", response_model=RoutineSettings)
def get_routines(keeper: Keeper) -> RoutineSettings:
    return keeper.routine_settings()


@router.put("/routines", response_model=RoutineSettings, dependencies=[Depends(owner_only)])
def put_routines(body: RoutineSettings, keeper: Keeper) -> RoutineSettings:
    return keeper.save_routine_settings(body)


@router.get("/today/checkins")
def today_checkins(keeper: Keeper, now: Now) -> dict[str, Any]:
    """Where today's check-ins stand (meals, walks, steps), for the app's Today screen."""
    state = keeper.day_state(now.date())
    s = keeper.routine_settings()
    return {"state": state, "goal": s.step_goal, "summary": routines.walk_hint(state, s)}


@router.get("/push/key")
def push_key(keeper: Keeper) -> dict[str, Any]:
    return {"key": keeper.settings.vapid_public_key if keeper.push_ready else None,
            "devices": len(keeper.push_devices()) if OWNER.get() == "owner" else 0}  # fmt: skip


@router.post("/push/subscribe", dependencies=[Depends(owner_only)])
def push_subscribe(body: webpush.Subscription, keeper: Keeper) -> dict[str, int]:
    if not keeper.push_ready:
        raise HTTPException(503, "Tara's notifications aren't set up on the server yet (VAPID keys).")
    return {"devices": keeper.add_push_device(body)}


class PushOff(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)


@router.post("/push/unsubscribe", dependencies=[Depends(owner_only)])
def push_unsubscribe(body: PushOff, keeper: Keeper) -> dict[str, int]:
    keeper.remove_push_device(body.endpoint)
    return {"devices": len(keeper.push_devices())}


@router.post("/push/test", dependencies=[Depends(owner_only)])
@limiter.limit("5/minute")
async def push_test(request: Request, keeper: Keeper) -> dict[str, bool]:
    ok = await keeper._deliver_push("Tara", "Notifications from Tara will arrive like this.")  # noqa: SLF001
    if not ok:
        raise HTTPException(422, "No device accepted it. Turn on Tara's notifications on your phone first.")
    return {"sent": True}
