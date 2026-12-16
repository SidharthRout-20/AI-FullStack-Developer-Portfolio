# Safarnaama launch: from Beta to Live

8 December 2026, with Claude Haiku's evaluation added on 16 December (run of 10 December). What changed, what was
measured and verified, and what the site owner still has to do by hand.
Every number here comes from a recorded run or a command whose output is quoted; nothing is projected unless it says
"estimate".

## Headline numbers

Measured on 30 golden trip requests, planned live on **Groq's free tier** (the site's default) with real map, weather
and route services. Recorded run: `products/safarnama/api/src/safarnama/evals/runs/groq-2026-12-08.json`. Rates
show the count and a 95% Wilson interval.

| Measure | Groq free tier (gpt-oss-120b / 20b) | Claude Haiku 5.5, effort low |
| --- | --- | --- |
| Invalid plans (a day missing or unparseable) | **0%** (0/30) [0–11%] | **0%** (0/30) [0–11%] |
| Places pinned on the map | **69%** (278/402) [65–74%] | **76%** (269/353) [72–80%] |
| Plans over budget: median overshoot | **99%** | **26%** |
| Time until the itinerary is on screen, p50 / p95 | **44 s / 78 s** | **38 s / 57 s** |
| Cost per trip at list price | **USD 0.0035 · ₹0.32** (6,733 tokens; free on the free tier) | **USD 0.0035 · ₹0.33** (10,556 tokens) |

Haiku was measured on the same 30 requests on 10 December 2026: recorded run
`products/safarnama/api/src/safarnama/evals/runs/anthropic-2026-12-10.json`, all 92 calls on `claude-haiku-5-5`.
On the same cost per trip it pins more places, overshoots a budget by far less when it does, and is faster at p95.

## The full evaluation table

| Measure | Groq (free tier), 8 Dec | Claude Haiku 5.5, 10 Dec |
| --- | --- | --- |
| Plans passing every check | 7% (2/30) [2–21%] | 7% (2/30) [2–21%] |
| … every check except the name check | 37% (11/30) [22–55%] | 43% (13/30) [27–61%] |
| Valid plans | 100% (30/30) [89–100%] | 100% (30/30) [89–100%] |
| Replies repaired (cut off and salvaged, or re-asked) | 3% (1/30) | 7% (2/30) |
| Places pinned on the map | 69% (278/402) [65–74%] | 76% (269/353) [72–80%] |
| Places the map and Wikidata couldn't confirm | 26% (104/402) [22–30%] | 24% (84/353) [20–29%] |
| Plans with a stop inside another, or the same sight twice | 0% (0/30) [0–11%]; 13 stops folded | 10% (3/30) [4–26%]; 20 stops folded |
| Feasible schedules (no overlaps, no day over 16 h, no leg over 5 h) | 97% (29/30) | 100% (30/30) |
| Estimate within budget | 80% (16/20) [58–92%] | 83% (19/23) [63–93%] |
| Plans over budget: median overshoot | 99% | 26% |
| Impossible budget flagged | 100% (1/1) | 100% (1/1) |
| Itinerary ready p50 / p95 | 44.2 s / 78.0 s | 38.0 s / 56.6 s |
| Guide p50 / p95 | 32.6 s / 56.9 s | 39.2 s / 73.7 s |
| Tokens per trip (mean) | 6,733 (2.7k in, 4.1k out) | 10,556 (4.4k in, 6.1k out) |
| Cost per trip, list price | USD 0.0035 · ₹0.32 (USD 1 = ₹92.73, Frankfurter, 8 Dec) | USD 0.0035 · ₹0.33 (USD 1 = ₹92.50, 10 Dec) |

Both columns are scored as the scorer stood on 10 December. Two scorer changes since then (16 December) move the
numbers; neither run was repeated:

- **Meals and moments are no longer places to pin** ("Lunch in Leh", "Breakfast at …", "Sunrise at …"). Pins become
  Groq 70% (206/293), Haiku 77% (260/339); plans passing every check become Groq 3% (1/30), Haiku 7% (2/30), because a
  plan's pinned share now leaves out its pinned restaurants too.
- **A sight named again as a meal stop now counts as a repeat** ("Om Beach" in the morning, "Om Beach" as dinner):
  Haiku's repeated-stop plans become 17% (5/30), Groq's stay 0%. The planner now folds that shape too (below): replayed
  on the recorded Haiku plans, 3 of the 5 are folded (Shivpuri, Hotel Shikhar, Leh Main Bazaar). The 2 left are
  a day's only stop, kept on purpose: Mahabaleshwar Temple again on Gokarna's departure day, and Nagarkot Viewtower
  for sunset, then for sunrise the next morning. A replay, not a new run.

How to read it:

- **"Passing every check" is strict on purpose.** A plan passes only if it is valid, at least 80% of its places are
  pinned, every unpinned place is confirmed on Wikidata, nothing is nested or repeated, the schedule is feasible and the
  estimate fits the budget (or an impossible budget is flagged). The name check is what fails most plans: 11 of 30 pass
  everything else.
- **"Couldn't confirm" is an upper bound on invented places, not an invented rate.** Of the 104, many are moments
  rather than places ("Sunrise at the Rann", "Lunch in Leh", "Fine-dining dinner"), some are real places that both free
  sources miss under the model's wording (Hampi Bazaar, Mani Bhavan, Al Fahidi Historical Neighbourhood, Toshogu
  Shrine), and some are restaurants that may or may not exist. The traveller sees every unpinned stop without a pin,
  never with an invented address.
- **The 4 over-budget plans are honest.** Goa (₹12,000 for two for 4 days), Malé (₹90,000 including flights from
  Kochi) and Kuala Lumpur (₹70,000 including flights from Chennai) are genuinely tight, and Jaipur was 2.6% over; each
  is shown to the traveller as "over" with the estimate. Kept as failures rather than relabelled after the fact.
- **Haiku's cost** is measured: it uses more tokens than Groq (10,556 a trip against 6,733), at a lower list price
  (USD 0.10 / 0.50 per million tokens in / out, `packages/py-core/src/appcore/llm/prices.py`), so a trip costs the
  same, USD 0.0035. The estimate made before the run (USD 0.0023) was low, because it assumed Groq's token counts.
- **Haiku's misses:** the name check fails as many plans as on Groq (2/30 pass everything); 4 plans went over budget
  (by a median 26%, against 99% on Groq); and 3 plans kept a repeated stop, which led to the fold change below.
- **Free-tier refusals are not failures.** When Groq's free tier had no model for a case, the case was re-run later
  (`--into`); all 30 were finally measured.

### Recommendation per task

| Task | Now | Recommendation |
| --- | --- | --- |
| understand (read the request) | gpt-oss-20b | Keep on Groq: short and cheap. It once wrote "N" for Nepal; that is now guarded (below). |
| plan, replan | gpt-oss-120b | Haiku, within the monthly budget (already the default when a key is set): more places pinned (76% against 69%), estimates much closer to the budget, p95 57 s against 78 s, at the same cost. It ties on the name check. |
| guide, companion, specialities, next ideas | gpt-oss-120b | Haiku too, with one cost: the guide is slower on Haiku (p95 74 s against 57 s). |
| receipt reading | Groq vision model | Stays on Groq (behind the switch, by design). |

## What changed

### 1. Paid model and cost tracking

- `safarnaama` is in the control room's `paid_for` list by default (`backend/app/control.py`): with an Anthropic key
  and room in the monthly budget (USD 15 by default, editable on `/control`), its tasks run on **Claude Haiku 5.5,
  effort low**; when the budget is spent they fall back to Groq. Receipt reading stays on Groq.
- Paid spend is kept per task as well as in total (`/control`, "Paid spend by task this month").
- Every model call in the live log now carries its provider and list-price cost; Safarnaama's calls carry the trip
  they belong to, so the Quality page shows **cost per trip** (mean, median, p95). The trip id never leaves the server.
- The free-tier assumptions were corrected: the router already reads Groq's real limits from response headers; the
  comments and docs that said "8k free tier" now say where the numbers come from. Groq's list prices for
  gpt-oss-120b are USD 0.33 / 0.71 per million tokens (Groq's own page), not the third-party figures quoted earlier.
- Fixed on the way: reading a receipt answered 503 on the live site, because the vision call didn't unwrap the switch
  (`ecosystem.scan_receipt`).

### 2. Public status

- **Safarnaama is marked Live** (`frontend/src/site/products.js`, verified 8 Dec 2026). The registry rule holds on the
  deployed site: trips persist (health: `storage: postgres`, `storage_ok: true`), sign-in is enabled
  (`/api/trips/account` → `enabled: true`), the principal workflow is used in production (31 Safarnaama calls in 30
  days, all answered) and it is covered by tests and this evaluation. Status note, modules, roadmap and stack were
  updated; ordering, booking, ratings and transit timetables stay "hand-off only".
- `products/safarnama/README.md` and the root README table say the same.
- The other products' entries are unchanged. One stale line remains in another product's note ("no accounts yet",
  `products.js` line 62), left alone because this work doesn't touch that product.

### 3. Plan-quality evaluation

- `products/safarnama/api/src/safarnama/evals/`: `golden.json` (30 cases: one-day trips, several cities, groups of
  six, an impossible budget, places outside India, a stop-inside-a-park trap, destinations without a photo; version 2
  on 16 December adds two Gokarna repeat traps from Haiku's run, for 32),
  `score.py` (metrics with Wilson intervals), and the owner's runner `python -m safarnama.evals`.
- CI only scores recorded runs; it never calls a model. The Quality page shows them as **safarnaama.plans**, one
  column per provider.
- While running it, the evaluation found and fixed four bugs:
  - **Singapore was refused as "a whole country".** GeoNames lists Singapore twice, as a city and as a country, and
    the bigger one won. A same-name city now wins over the country.
  - **Kathmandu was "not on the map".** The small model wrote `"country": "N"`. A one-letter country is now dropped,
    a two-letter code ("NP") matches the geocoder's country code, and the prompt asks for the full English name.
  - **A map service that didn't answer said the place doesn't exist.** It now says to try again in a minute.
  - **The checker was unfair.** It ignored Wikidata aliases ("Golden Temple" is Harmandir Sahib) and plurals
    ("Dilwara Temples"), and counted a refused request as "not found". It also counted meals as nested stops, which
    the planner never folds.

### 4. Fixes the brief listed

- **Nested and repeated stops** (the Munnar case, `stops.fold_nested`): a stop inside an area already planned that
  day (Anamudi Peak inside Eravikulam National Park), or the same sight twice, becomes one visit with "Includes …"
  in its note. Never folded: pinned or added stops, meals, a day's only stop. Measured: 0 of 30 plans left with one
  on Groq, 3 of 30 on Haiku. Since 16 December the fold also takes a meal stop named exactly like a sight the plan
  already visits (Haiku writes "Om Beach" as dinner after a morning at Om Beach): the sight stays and the meal step
  puts a real restaurant in the slot. "Kandy Lake Club" or "Anjuna Beach Shacks" next to the sight are real places to
  eat and stay. Two false matches were fixed on the way: a restaurant is never an area ("Kudle Palace Restaurant"
  doesn't contain Kudle Beach), and "Patan Durbar Square" is not a repeat of "Kathmandu Durbar Square".
- **Budget level:** Quick Plan sends the spending level it shows (budget / comfort / treat) as `stay_level`, and the
  planner and the guide use it, so a "comfort" budget no longer gets treat-level stays.
- **Photos for 13 destinations** (Delhi, Bhuj, Mumbai, Mount Abu, Mysuru, Kochi, Varkala, Gokarna, Malé, Kandy,
  Kuala Lumpur, Seoul, Prague): free-licensed Wikimedia Commons photos, cropped to 4:3 WebP and credited in
  `web/src/photos.js`, made by `web/scripts/add_photo.py`, which checks the licence first. **Approve or swap them**
  (list below).
- **Mobile:** on touch screens inputs are at least 16 px (no zoom-on-focus in iOS Safari), buttons and tabs at least
  24 × 24 px (WCAG 2.2 target size), and the header name no longer truncates. Audited in Chrome emulating iPhone SE,
  iPhone 13 and Pixel 7 on `/safarnaama` and `/safarnaama/example-jaipur`: 25 issues before, none after. Emulation is
  not real Safari: the phone checklist below covers that.

### 5. Heads-up alerts (Stage 5)

For the days ahead, `GET /api/trips/{id}/disruptions` finds:

- rain (60% or more at the visit hour) at an outdoor stop;
- heat (feels like 35 °C or more, between 11:00 and 16:00) at an outdoor stop;
- a stop closed at its planned time;
- a leg that can't be made in the time between stops.

Each comes with a fix: swap with an indoor stop, move the time, reorder the day, or, when nothing fits, indoor
alternatives. The trip page shows a banner ("Heads-up for the days ahead"); the owner applies a fix with one tap.
The server re-checks that the alert still holds before changing anything, and shared viewers can only read. No push
notifications. 8 tests, at least one per rule.

### 6. Public transport: researched, not built

Transitous (free, keyless, MOTIS) is the only free multi-city source. Its terms ask for open-source, non-commercial
use, a User-Agent with contact details and attribution, and it flags heavy use (more than 720 trip requests a day). Its India coverage
is Delhi Metro, Hyderabad Metro, Bengaluru's BMTC, KSRTC, APSRTC, TGSRTC, Flixbus and a community Indian Railways
feed; nothing for Mumbai, Chennai, Kolkata, Kochi, Pune or Jaipur. Not built: it would cover a minority of trips and
put a contact address in every request. The "not integrated" label stays.

### 7. Ready for a crowd

Load test, local, real app in-process (FastAPI with SQLite), model stubbed at realistic speed (understand 2 s, plan
20 s), map at 0.2 s a stop, every visitor on its own IP (`scratchpad/loadtest.py`, not in the repo):

| Scenario | Result |
| --- | --- |
| 30 at once, free-tier limits | 3 planned, 27 got **429 + `Retry-After: 60`** and a plain sentence; no broken streams |
| 30 at once, paid limits | **30/30 full plans**, p50 23.1 s, p95 23.2 s (the stub's 22 s plus overhead); health p95 13.5 ms during the burst |
| 60 at once, paid limits | 30 planned, 30 got 429 with a 60 s countdown; no errors |
| One IP, 8 plans at once | 6 planned, 2 refused by the per-IP limit (6 a minute); the planner shows "Too many requests" and retries after 30 s |
| One IP, 8 plans one after another | 8/8 (a plan takes ~23 s, so one person never hits the limit) |

The busy message now only mentions a free tier when the site is on one.

Platform limits, from the providers' docs (read 8 Dec 2026):

- **Vercel Hobby, Fluid compute:** default and maximum function duration **300 s**, streaming included
  (`vercel.com/docs/functions/configuring-functions/duration`). The slowest itinerary in the evaluation took 126 s
  (Bali); p95 78 s. No `maxDuration` is set in the repo, so the default applies. One Fluid instance serves several
  requests at once; Vercel documents no Hobby concurrency number.
- **Neon:** the pooled endpoint (`-pooler` in the host name) accepts up to 10,000 client connections
  (`neon.com/docs/connect/connection-pooling`). Each server instance keeps **one** shared connection
  (`appcore/db.py`), so connections grow with instances, not with requests.
- **Shared capacity across instances** is soft: two instances checking at the same moment can both start, so a burst
  can briefly go a little over the per-minute limit. That is acceptable for a courtesy limit; the per-person daily
  limit and the per-IP limit still hold.

**Safe numbers.** These are measured limits, not traffic estimates:

- **Free tier: 3 plan starts a minute**, by design, plus about 30 full trips a day on the largest free model (200k
  tokens a day ÷ ~6k tokens a trip) before the router moves to smaller free models and refusals become likely.
  Everyone else gets a countdown or the example trips.
- **Haiku on: 30 plan starts a minute**, verified end to end locally. The remaining unknown is the Anthropic
  account's own rate limit, which depends on its usage tier; check it in the Console before posting. At the measured
  USD 0.0035 a trip, USD 15 covers roughly 4,300 trips a month.

**Example trips** (Rishikesh, Jaipur, Munnar & Alleppey, Tokyo) open from snapshots without any model call: the only
API request an example page makes is `/api/trips/account`.

## What was verified

| Check | Result |
| --- | --- |
| Safarnaama API: `pytest`, `ruff check`, `ruff format --check` | 125 passed; clean; clean |
| Portfolio backend: `pytest`, `ruff check` | all passed; clean |
| Frontend: `vitest`, `eslint` | 73 passed; clean |
| Safarnaama web: `vitest`, `eslint`, `build` | 62 passed; clean; built |
| Quality page in Chrome, local backend | the plans table renders the recorded run, no console errors |
| Mobile audit (Chrome emulation, 3 devices, 2 pages) | no issues |
| Deployed site, 8 Dec | health ok on Postgres, sign-in enabled |
| Live evaluation on Groq | 30/30 measured (6 re-run after free-tier refusals or a fixed bug) |
| Haiku evaluation, 10 Dec | 30/30 measured, all on `claude-haiku-5-5` (effort low) |

Not verified: the deployed site with these changes (nothing is deployed yet), the production `DATABASE_URL` host
(it isn't on this machine), real iOS Safari, and the Anthropic integration against the live API.

## What the owner must do

1. **Commit, push and merge** this work (small commits are listed in the hand-over message).
2. **Check the production database URL** in Vercel: its host should contain `-pooler`. If it doesn't, switch to
   Neon's pooled connection string.
3. **Optional: buy Anthropic credit**, then add `ANTHROPIC_API_KEY` in Vercel (Production) and redeploy. On `/control`:
   choose Claude Haiku 5.5, check the monthly budget (USD 15 default) and make sure **Safarnaama** is ticked. A
   saved control-room setting from before this change overrides the new defaults.
4. **Haiku evaluation: done** (10 Dec, `evals/runs/anthropic-2026-12-10.json`, about USD 0.11 for 30 trips). To
   measure the fold change and the two new Gokarna cases, run it again on golden version 2 (32 trips):
   `python -m safarnama.evals --provider anthropic`, then
   `python -m safarnama.evals --verify src/safarnama/evals/runs/anthropic-<date>.json`, and commit the run file.
5. **Check the Anthropic rate limits** for the account (Console → Limits) before posting, if Haiku is on.
6. **Optional, on a paid Groq plan:** set `SAFARNAAMA_PLANS_PER_MINUTE` and `SAFARNAAMA_GUIDES_PER_MINUTE` in Vercel.
7. **Approve the 13 photos** (or ask for swaps):

| Place | Photo | Author | Licence |
| --- | --- | --- | --- |
| Delhi | India Gate | AKS.9955 | CC BY-SA 4.0 |
| Bhuj | Aina Mahal | Nizil Shah | CC BY-SA 3.0 |
| Mumbai | Gateway of India | A.Savin | Free Art Licence |
| Mount Abu | Nakki Lake | CorrectKnowledge | CC BY-SA 3.0 |
| Mysuru | Chamundeshwari Temple | Rithwik | Public domain |
| Kochi | Chinese fishing nets, Fort Kochi | Vyacheslav Argenberg | CC BY 4.0 |
| Varkala | Varkala Beach | Kondephy | CC BY-SA 4.0 |
| Gokarna | A beach at Gokarna | Aleksriis | CC BY-SA 4.0 |
| Malé | Malé Friday Mosque | Zairon | CC BY-SA 4.0 |
| Kandy | Temple of the Tooth | A.Savin | Free Art Licence |
| Kuala Lumpur | Petronas Towers, from KL Tower | Frostpolar | CC BY-SA 4.0 |
| Seoul | Bukchon Hanok Village | Bgag | CC0 |
| Prague | Charles Bridge | A.Savin | Free Art Licence |

8. **Do the 10-minute phone check** below on a real iPhone (Safari) and a real Android phone (Chrome), after the deploy.

## 10-minute phone checklist

Do it on mobile data, not Wi-Fi, once on each phone. Tick each line.

1. **Open** `/safarnaama`. The header shows "Safarnaama" in full; nothing is cut off or overlapping. *(30 s)*
2. **Tap the destination field.** The page does not zoom in (iOS). The keyboard doesn't hide the field. *(30 s)*
3. **Plan a trip in four taps**: a suggested destination (its photo loads), a date, "Couple", plan. The steps show as
   it works; the itinerary appears in about a minute. *(2 min)*
4. **Scroll the days.** Each stop shows a time; most have a map pin; a stop inside a park says "Includes …" rather
   than appearing twice. *(1 min)*
5. **Open the map**, pinch to zoom, tap a pin. *(30 s)*
6. **Edit a stop**: change its time, move it, and check the change survives a reload. *(1 min)*
7. **Heads-up alerts:** on a trip in the next few days with an outdoor stop and rain forecast, the banner shows; tap
   the fix and check the day changed. If no alert is due, check that no banner appears. *(1 min)*
8. **Sign in**, then open the same trip on the other phone or a laptop. *(1 min)*
9. **Example trip:** open `/safarnaama/example-jaipur`. It loads at once and says it's an example. *(30 s)*
10. **Busy path:** start three or four plans quickly from one phone. You see a countdown, never a broken page. *(1 min)*
11. **Tap targets:** every button, tab and chip is easy to hit with a thumb; nothing needs two tries. *(30 s)*
12. **Quality page:** `/quality` shows "Safarnaama plan quality" with the Groq column. *(30 s)*

## Files

- API: `stops.py` (folding), `alerts.py` (new), `service.py` (stay level, trip tags, fold, disruptions, geocoding
  fixes), `api.py` (stay level, disruption routes, trip tags), `capacity.py` (paid limits, wording), `ecosystem.py`
  (receipt fix, map-busy), `tasks.py` (comments), `evals/` (new).
- Web: `QuickPlan.jsx` (stay level), `Disruptions.jsx` (new), `App.jsx`, `api.js`, `photos.js` + 13 photos,
  `scripts/add_photo.py`.
- Shared: `appcore/llm/prices.py` (new), `appcore/llm/router.py` (call tags), `web-core` `core.css` (touch sizes),
  `ui.jsx` (header).
- Portfolio: `backend/app/control.py`, `traffic.py`, `evals.py`, `main.py`; `frontend/src/site/ControlPage.jsx`,
  `QualityPage.jsx`, `products.js`.
- Docs: this file, `docs/HOW_IT_WORKS.md` (3.13 to 3.15), `docs/SECURITY_AND_DATA.md`, both READMEs.
