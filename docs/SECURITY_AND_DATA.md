# Security and data

What the application stores, where, who can see it, and how the network around it is protected. Written for engineers
reviewing the code and for anyone asking "is my data safe here?". The identity model itself is explained in
[HOW_IT_WORKS.md, 3.7](HOW_IT_WORKS.md#37-identity-sign-in-and-per-person-data).

- [1. The short answer](#1-the-short-answer)
- [2. What is stored, and where](#2-what-is-stored-and-where)
- [3. What stays in the browser, and why](#3-what-stays-in-the-browser-and-why)
- [4. Keeping people apart](#4-keeping-people-apart)
- [5. Network security](#5-network-security)
- [6. What is never stored](#6-what-is-never-stored)
- [7. Known limits and next steps](#7-known-limits-and-next-steps)

---

## 1. The short answer

- **Every product keeps each person's data on the server, in Postgres** (Neon in production; SQLite files locally),
  and every read and write is filtered by who is calling. Another person's id gets a 404, as if it didn't exist.
- **Who is calling** is a signed-in account (Google or emailed link, verified JWT), or otherwise an anonymous random
  token this browser made. The server only ever stores hashes of them.
- **The browser keeps** only identity tokens, preferences, and a few things that are private by design (Tara's chat
  transcripts, the portfolio Q&A history). Section 3 lists every key.
- **Checked on the live site** (29 Nov 2026): two fresh anonymous people, 20 of 20 isolation checks passed across Tara,
  Safarnaama, Jasoos and CodeLens (section 4).

## 2. What is stored, and where

Each store is a Postgres schema of the same name (`appcore.db`); `DocStore` keeps JSON documents in one `docs` table
per schema, with parameterised SQL only.

| Product | What is kept on the server | Store (schema) | Who can read it | How long |
| --- | --- | --- | --- | --- |
| Tara | Saved things: reminders, bills, where things are, lists, occasions, subscriptions, photos attached to them | `keeper` (rows carry an `owner` column) | That person only (owner hash on every query) | Until deleted; unattached photos after 24 h |
| Safarnaama | Trips: plan, guide, budget and split, bookings, expenses, saved places, the chosen stay level | `tripweaver` | The owner; people holding the trip's share key see the plan (not owner-only fields) | Until deleted |
| Safarnaama | Map lookups (place name → coordinates), no personal data | `tripweaver`, collection `geo` | Server only | Found: 30 days; not found: 3 days |
| Safarnaama | AI capacity ledger: kind (plan or guide), time, the first 16 characters of the owner hash; never the prompt | `tripweaver`, collection `ai_capacity` | Server only | 2 days |
| CodeLens | Indexed public GitHub repositories, their chunks and search index, who indexed each | `codelens` | Listed and deletable only by whoever indexed it; the link opens for anyone (public code, shareable with a new joiner) | Until deleted |
| Jasoos | Investigations: the logs and notes you paste (secrets redacted before anything is stored or sent to the model), the analysis | `efi` | That person only | Until deleted |
| Site | Visits: path, referring site, screen-width class, link tag; the visitor is a salted hash that changes daily (no IPs, no cookies) | `visits` | The site owner (Insights) | Kept (no personal data) |
| Quality | Eval results (every run); the live call log: product, feature, provider, model, outcome, latency, tokens, list-price cost, and for Safarnaama the trip id the call belonged to (no content) | `evals` | Public, except the trip id: it is only used to add up the cost per trip and never leaves the server | Results: kept; calls: 30 days |
| Control room | Model provider settings, product switches, change history, monthly paid spend (in total and per task) | `control` | The site owner | Kept |

Secrets (API keys, the database URL, the owner key) live only in server environment variables; they are never sent to
the browser, logged, or returned (a security control checks every public response).

## 3. What stays in the browser, and why

| Key (localStorage unless noted) | What | Why not the server |
| --- | --- | --- |
| `site-visitor` | Random anonymous id (`X-Visitor`) | It *is* the identity; the server stores only its hash |
| `tripweaver-owner-token`, `efi-owner-token` | Safarnaama's and Jasoos's anonymous owner tokens | Same: identity, hashed on the server |
| `tara-owner-key` | The site owner's key, on the owner's own devices | Owner identity |
| Neon Auth session | Sign-in session (Neon's cookie and token) | Managed by the sign-in provider |
| `site-skin`, `theme-mode`, `safarnaama-palette`, Tara's voice settings (`tijori-voice`) | Preferences | Per device by nature |
| `tara-chats:<account>` | Tara's conversations (capped at 25, deletable) | Private by design: no chat transcripts on the server. The things Tara saves for you are on the server |
| `documind.sessions.v1` | "Ask about my work" chat history | Same: no transcripts on the server |
| `safarnaama-origin`, `safarnama-from` | The starting city you typed last | A convenience to prefill a form; the guide stores the origin it was made with |
| `tripweaver-last-<trip>` | An offline copy of a trip you opened | A cache for poor connections; the trip itself is on the server |
| `safarnaama-away` | Which booking site you left for, to ask "did you book it?" when you're back (two days at most) | Short-lived UI state; nothing is sent until you answer |
| `safarnaama-level-<trip>` | Someone else's "what if" stay level on a shared trip | The owner's choice is on the trip (server); this is a private preview |
| Day-part ticks, CodeLens week-plan ticks | Progress ticks | Personal progress on this device (see section 7) |
| `keeper-alerts-shown` | Which reminder alerts already rang | UI state |
| Share key (sessionStorage) | A trip's share key from a link | Lives only for the tab |

## 4. Keeping people apart

- **One identity for every product** (`backend/app/identity.py`; Safarnaama and Jasoos have equivalent dependencies).
  Precedence: owner key, then a verified sign-in, then the browser token. Nothing in a request body can choose the
  identity; only hashes are stored.
- **Every query filters by it.** Tara sets the owner in a context variable that every store method reads; Safarnaama,
  Jasoos and CodeLens compare the stored owner hash or tenant list.
- **Not found, not forbidden.** Another person's ids answer 404, so ids can't be probed.
- **Signing in** moves what this browser made into the account (`/claim` endpoints), so it follows the person to
  other devices.
- **Live check** (`isolation_probe.py` style: two fresh anonymous identities A and B, no model calls, everything A
  made deleted afterwards). Results on the live site, 29 Nov 2026:

| Product | Checks | Result |
| --- | --- | --- |
| Tara | B's list doesn't show A's saved thing; B can't change or delete it (404); no identity → 401; A deletes it | 6 / 6 |
| Safarnaama | B's list doesn't show A's trip; B can't open it without the share key, or with a wrong one; B can't delete it; A deletes it | 6 / 6 |
| Jasoos | B's list doesn't show A's investigation; B can't open or delete it; A deletes it | 5 / 5 |
| CodeLens | B's list doesn't show another person's repo; B can't delete it; it's still there afterwards | 3 / 3 |

## 5. Network security

| Control | Where | Notes |
| --- | --- | --- |
| HTTPS only, HSTS (2 years, preload) | Vercel edge, both projects | HTTP answers 308 to HTTPS |
| CORS allow-list, never credentials | `backend/app/main.py` | Other origins get no `Access-Control-Allow-Origin`; preflight from them fails |
| API security headers | `appcore.security.SecurityHeadersMiddleware` | `nosniff`, referrer policy, `default-src 'none'; frame-ancestors 'none'` CSP, `no-store`, `X-Frame-Options: DENY` |
| Site security headers | `frontend/vercel.json` | `nosniff`, referrer policy, `X-Frame-Options: DENY`, permissions policy, COOP; an enforced Content-Security-Policy (scripts only from the site, no inline scripts, connections only to the API and the sign-in service). It ran report-only first: every main page in both skins, trip pages with maps and hotel photos, and the start of Google sign-in reported nothing it would block (the one report, zod's `Function('')` probe, is caught by zod, which then runs without it) |
| Production mode | `CoreSettings.is_production` | On Vercel production the interactive API docs and schema are hidden |
| Rate limits | `slowapi` on every costly or abusable endpoint | e.g. indexing 5/min, readiness 20/min, trip planning 6/min (verified live: the 21st readiness request in a minute gets 429) |
| Shared AI capacity | `safarnama/capacity.py` | Site-wide: 3 plans and 4 guides start per rolling minute, 10 plans per traveller a day, counted in Postgres so every serverless instance shares the count; over it, 429 with `Retry-After` |
| Input limits | Pydantic models with bounded fields | Oversized input is refused before any model sees it |
| Owner-only and admin APIs | Insights, control room, router diagnostics | Without the key: 401/403/503, or 404 when no admin key is configured |
| Prompt-injection guard | Portfolio Q&A pipeline | Instruction-override phrasing is refused before the model |
| Secret redaction | Jasoos (`efi/redact.py`) | Credentials masked before storing or sending; an artifact that still matches is rejected |
| Paid spend cap | Control room | A paid model needs a monthly budget; evals never spend it |
| Certificate checks | Every outbound HTTPS client | Never disabled (`appcore.tls` adds the OS trust store, it doesn't bypass it) |

The Quality page's **security suite** exercises 13 of these against the running app on every run.

## 6. What is never stored

- Prompts and model answers in any log (the call log in `evals` holds metadata only; router decisions in memory are
  metadata only).
- IP addresses, raw identity tokens, JWTs, Google user ids (only salted hashes).
- Tara's chat transcripts and the portfolio Q&A history (browser only).
- Payment details: hotel bookings happen on Nuitee's booking site; Safarnaama never takes a payment.

## 7. Known limits and next steps

| Limit | Why it is like this | Next step |
| --- | --- | --- |
| Per-IP rate limits are counted per serverless instance | slowapi keeps counters in memory | The costly part (Safarnaama's AI planning) now has a shared, site-wide count in Postgres; a shared store for slowapi (Upstash Redis has a free tier) would make the per-IP limits global too |
| Tara's chats don't follow a signed-in person to another device | Transcripts are kept off the server on purpose | Opt-in sync for signed-in accounts, deletable in one place |
| Progress ticks (CodeLens week plan, Safarnaama day parts) are per device | Small UI state | Store them with the repo or trip for signed-in people |
| Tokens and the owner key are in localStorage | Simple, works without cookies across two domains | The enforced CSP blocks injected and third-party scripts, the usual way such tokens are stolen; httpOnly cookies on one domain would remove the rest |
| No one-click "delete all my data" | Each item can be deleted where it is | One endpoint per identity that deletes across products |
