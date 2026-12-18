# Tara on iPhone (and Android): "Hey Siri, Tara", check-ins and notifications

Free, no App Store. Three pieces:

1. **"Hey Siri, Tara"**: an iOS Shortcut named *Tara* sends what you say to Tara's backend and speaks the answer,
   then listens for the next thing. Works hands-free, even with the phone locked. Siri only rings the doorbell:
   Tara's own agent understands, remembers (follow-ups within 10 minutes keep their context) and acts.
2. **Daily check-ins**: at 19:45 Tara asks "Had dinner yet?". Reply on the notification (*Had it* / *Not yet*) or
   say it ("I had dinner", "not yet", "I walked"). *Had it* → a brisk-walk nudge 15 minutes later. *Not yet* → asked
   again in 30 minutes, at most twice. At 20:30, if steps are below the goal, one nudge with what's left.
   All times are in Tara → Today → *Daily check-ins*. (`backend/app/keeper/routines.py`)
3. **Tara's own notifications** (Web Push): reminders and check-ins arrive as Tara, with Tara's icon.

iOS keeps always-on "Hey …" listening for Siri alone, so a custom "Hey Tara" only works while Tara is open on
screen (Tara → Settings → *Hey Tara*). From anywhere else, "Hey Siri, Tara" is the way in.

## 1. Backend settings (once)

On the backend's Vercel project → Settings → Environment Variables, then redeploy:

| Variable | Value |
| --- | --- |
| `TARA_OWNER_KEY` | a long random string (already set if Tara's code proposals work). The Shortcuts send it. |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | from `python backend/scripts/vapid_keys.py` (keep the private one secret) |
| `VAPID_SUBJECT` | `mailto:` your email |
| `SITE_URL` | the portfolio's public URL, so "open CodeLens" from Siri opens the page |
| `CRON_SECRET` | already set for reminders. cron-job.org must call `/api/cron/tick` **every minute**. |

## 2. Turn on Tara's notifications on the iPhone (iOS 16.4+)

1. Open the portfolio's `/keeper` in **Safari** → Share → **Add to Home Screen**.
2. Open **Tara from the Home Screen icon** (not Safari), enter your owner key once if asked.
3. Today → **Tara's notifications** → *Turn on for this device* → Allow → *Send a test*.

On iPhone, tapping a notification opens Tara (iOS shows no buttons on web notifications): answer by voice there,
or with "Hey Siri, Tara, I had dinner". On Android (the Tara app, `android/README.md`) the notification shows
*Had it* / *Not yet* buttons that answer without opening anything.

## 3. The "Tara" Shortcut ("Hey Siri, Tara")

Shortcuts app → **+** → name it **Tara**. Add these actions in order:

1. **Dictate Text**. Stop Listening: *After Pause*. Language: English (India).
2. **Get Contents of URL**
   - URL: `https://ai-full-stack-developer-portfolio-b.vercel.app/api/keeper/siri`
   - Method: **POST**. Headers: `X-Tara-Owner-Key` = your owner key (and `X-Keeper-Key` if you set one).
   - Request Body: **JSON**, one Text field: `text` = *Dictated Text*.
3. **Get Dictionary Value** `speak` from *Contents of URL* → **Speak Text** (*Dictionary Value*).
4. **Get Dictionary Value** `open_url` from *Contents of URL* → **If** *Dictionary Value* **has any value** →
   **Open URLs** (*Dictionary Value*) → End If. (Calls, messages, emails and links Tara prepared.)
5. **Get Dictionary Value** `timer_minutes` → **If** it **is greater than** 0 → **Start Timer** for that many
   minutes → End If.
6. **Get Dictionary Value** `then` → **If** it **is** `listen` → **Run Shortcut** *Tara* → End If.

Say **"Hey Siri, Tara"**, wait for the dictation sound, then talk. Say "that's all" or "bye" to stop.

More ways to start it, all free:
- **Action Button** (iPhone 15 Pro and later): Settings → Action Button → Shortcut → *Tara*.
- **Back Tap**: Settings → Accessibility → Touch → Back Tap → Double Tap → *Tara*.
- **Apple Watch** and **CarPlay**: "Hey Siri, Tara" runs the same Shortcut.

## 4. Steps from Apple Health ("Tara steps")

A web page can't read Apple Health; a Shortcut can. New Shortcut **Tara steps**:

1. **Find Health Samples** where Type *is* Steps and Start Date *is today*. Group By: **Day**.
2. **Calculate Statistics**: *Sum* of Health Samples.
3. **Get Contents of URL** → `…/api/keeper/health/steps`, POST, the same header,
   JSON body: `steps` (Number) = *Statistics Result*.

Then Shortcuts → Automation → **+** → *Time of Day* → 18:00, daily → **Run Immediately** → Run Shortcut *Tara steps*.
Add the same at 19:40 and 21:00, so the walk nudge and the evening steps check have a fresh count.

Ask any time: "Hey Siri, Tara, how many steps so far?"

## Android

The Tara app (`android/README.md`) gets the same notifications with one-tap buttons. Android can also run Tara as a
real background "Hey Tara" assistant, which iOS can't: that needs a native app and is a later phase.
