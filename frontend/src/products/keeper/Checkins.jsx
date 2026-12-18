/**
 * Tara's own phone notifications (Web Push) and the daily check-ins: "Had dinner yet?", a brisk-walk nudge after
 * the meal, and a steps check against the daily goal. The server's scheduler sends them (app.keeper.routines).
 *
 * iPhone: Tara must be opened from the Home Screen (Safari → Share → Add to Home Screen) for notifications to work.
 */
import { BellRing, Check, Footprints, Send, Utensils } from 'lucide-react'
import { useEffect, useState } from 'react'
import { registerServiceWorker } from '@appcore/web/device'
import { keeperApi } from './api'

const field = 'w-full rounded-lg border border-white/10 bg-ink-950/40 px-2.5 py-1.5 text-[13px] text-white outline-none focus:border-amber-400/60'

const isIos = () => typeof navigator !== 'undefined' && /iPhone|iPad|iPod/.test(navigator.userAgent)
const standalone = () =>
  typeof window !== 'undefined' && (window.matchMedia?.('(display-mode: standalone)').matches || navigator.standalone === true)
const pushSupported = () => typeof window !== 'undefined' && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window

function b64ToBytes(b64) {
  const s = atob((b64 + '='.repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(s, (c) => c.charCodeAt(0))
}

/** Turn on Tara's notifications on this device. */
export function TaraNotificationsCard({ onToast }) {
  const [info, setInfo] = useState(null)
  const [on, setOn] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    void keeperApi.pushKey().then(setInfo).catch(() => setInfo(null))
    if (pushSupported())
      void navigator.serviceWorker.getRegistration('/').then((r) => r?.pushManager.getSubscription()).then((s) => setOn(!!s)).catch(() => {})
  }, [])

  const enable = async () => {
    setBusy(true)
    try {
      if ((await Notification.requestPermission()) !== 'granted') throw new Error('Notifications are blocked for Tara in this browser’s settings.')
      const reg = (await registerServiceWorker()) ?? (await navigator.serviceWorker.ready)
      const sub =
        (await reg.pushManager.getSubscription()) ??
        (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(info.key) }))
      const r = await keeperApi.pushSubscribe(sub.toJSON())
      setOn(true)
      setInfo({ ...info, devices: r.devices })
      onToast('Tara can now notify this device')
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Could not turn on notifications')
    } finally {
      setBusy(false)
    }
  }

  const test = async () => {
    try {
      await keeperApi.pushTest()
      onToast('Sent. It should arrive in a few seconds.')
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Test failed')
    }
  }

  let body
  if (!info?.key) body = <p className="text-[12px] text-ink-500">Not set up on the server yet: add the VAPID keys to the backend (docs/TARA_IPHONE.md).</p>
  else if (isIos() && !standalone())
    body = <p className="text-[12px] text-ink-400">On iPhone: tap Share → <span className="text-white">Add to Home Screen</span>, open Tara from there, then come back here.</p>
  else if (!pushSupported()) body = <p className="text-[12px] text-ink-500">This browser can’t receive Tara’s notifications.</p>
  else
    body = (
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => void enable()} className="chip bg-amber-500/15 text-amber-100">
          <BellRing className="size-3.5" /> {on ? 'On for this device' : 'Turn on for this device'}
        </button>
        {on && (
          <button type="button" onClick={() => void test()} className="chip">
            <Send className="size-3.5" /> Send a test
          </button>
        )}
      </div>
    )

  return (
    <section className="rounded-2xl border border-white/[0.07] bg-ink-900/60 p-4">
      <div className="flex items-center gap-2">
        <BellRing className="size-4 text-amber-300" />
        <h2 className="text-[14px] font-semibold text-white">Tara’s notifications</h2>
        <span className="ml-auto text-[11.5px] text-ink-500">{info?.devices ? `${info.devices} device${info.devices > 1 ? 's' : ''}` : 'free · no app store'}</span>
      </div>
      <p className="mb-3 mt-1 text-[12.5px] text-ink-400">Reminders and check-ins arrive as Tara, even when Tara is closed.</p>
      {body}
    </section>
  )
}

/** The daily check-ins: meals, the walk after, and steps. */
export function CheckinsCard({ onToast }) {
  const [s, setS] = useState(null)
  const [today, setToday] = useState(null)

  useEffect(() => {
    void keeperApi.routines().then(setS).catch(() => setS(null))
    void keeperApi.todayCheckins().then(setToday).catch(() => setToday(null))
  }, [])

  if (!s) return null
  const set = (k, v) => setS({ ...s, [k]: v })
  const save = async () => {
    try {
      setS(await keeperApi.saveRoutines(s))
      onToast('Check-ins saved')
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Could not save')
    }
  }
  const row = 'flex items-center gap-2 text-[12.5px] text-ink-300'

  return (
    <section className="rounded-2xl border border-white/[0.07] bg-ink-900/60 p-4">
      <div className="flex items-center gap-2">
        <Footprints className="size-4 text-amber-300" />
        <h2 className="text-[14px] font-semibold text-white">Daily check-ins</h2>
        <label className="ml-auto flex items-center gap-1.5 text-[12px] text-ink-400">
          <input type="checkbox" checked={s.enabled} onChange={(e) => set('enabled', e.target.checked)} /> On
        </label>
      </div>
      <p className="mt-1 text-[12.5px] text-ink-400">
        Tara asks if you’ve eaten, then nudges a brisk walk. Reply on the notification, or just say “I had dinner”, “not yet” or “I walked”.
      </p>
      {today?.summary && <p className="mt-2 text-[12.5px] text-emerald-300">Today: {today.summary}</p>}

      <div className="mt-3 grid gap-2 md:grid-cols-2">
        <label className={row}>
          <input type="checkbox" checked={s.dinner} onChange={(e) => set('dinner', e.target.checked)} />
          <Utensils className="size-3.5" /> Dinner check at
          <input type="time" className={`${field} !w-28`} value={s.dinner_check} onChange={(e) => set('dinner_check', e.target.value)} />
        </label>
        <label className={row}>
          <input type="checkbox" checked={s.lunch} onChange={(e) => set('lunch', e.target.checked)} />
          <Utensils className="size-3.5" /> Lunch check at
          <input type="time" className={`${field} !w-28`} value={s.lunch_check} onChange={(e) => set('lunch_check', e.target.value)} />
        </label>
        <label className={row}>
          Walk nudge
          <select className={`${field} !w-24`} value={s.walk_after_min} onChange={(e) => set('walk_after_min', Number(e.target.value))}>
            {[0, 10, 15, 20, 30].map((m) => <option key={m} value={m}>{m} min</option>)}
          </select>
          after eating, for
          <select className={`${field} !w-24`} value={s.walk_min} onChange={(e) => set('walk_min', Number(e.target.value))}>
            {[10, 15, 20, 30].map((m) => <option key={m} value={m}>{m} min</option>)}
          </select>
        </label>
        <label className={row}>
          Step goal
          <input type="number" min="1000" step="500" className={`${field} !w-24`} value={s.step_goal} onChange={(e) => set('step_goal', Number(e.target.value))} />
          checked at
          <input type="time" className={`${field} !w-28`} value={s.step_check} onChange={(e) => set('step_check', e.target.value)} />
        </label>
      </div>
      <button type="button" onClick={() => void save()} className="chip mt-3 bg-amber-500/15 text-amber-100">
        <Check className="size-3.5" /> Save
      </button>
    </section>
  )
}
