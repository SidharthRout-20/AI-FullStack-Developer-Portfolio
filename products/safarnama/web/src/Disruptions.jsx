/**
 * Proactive disruption alerts: what could spoil a stop still ahead (rain or heat at an outdoor stop, a place closed at
 * the planned time, a leg you can't make), checked from the trip's stored forecast, opening hours and routes each time
 * the trip is opened or its forecast refreshed. Each alert says where it comes from and offers at most one fix; the
 * owner applies it with one tap (the tap is the confirmation), and the server re-checks it's still suggested first.
 * Nothing is sent as a notification.
 */
import { Clock, CloudRain, Route, Sun } from 'lucide-react'
import { useEffect, useState } from 'react'
import { errorText } from '@appcore/web/http'
import { localDate } from './logic'

const ICON = { rain: CloudRain, heat: Sun, closed: Clock, leg: Route }
const SHOWN = 3

export function Disruptions({ trip, api, owner, keep, setNote }) {
  const [list, setList] = useState([])
  const [busy, setBusy] = useState(null)
  const [all, setAll] = useState(false)
  const today = localDate()
  useEffect(() => {
    let live = true
    api.disruptions(today).then((d) => live && setList(d.disruptions ?? [])).catch(() => live && setList([])) // an older server: no alerts
    return () => {
      live = false
    }
  }, [api, today, trip.version, trip.weather_updated_at])
  if (!list.length) return null
  const apply = async (x) => {
    setBusy(x.id)
    try {
      const out = await api.applyFix(x.id, today)
      keep(out.trip)
      setList(out.disruptions ?? [])
      setNote(`Done: ${x.fix.text}`)
    } catch (e) {
      setNote(errorText(e))
      api.disruptions(today).then((d) => setList(d.disruptions ?? [])).catch(() => {})
    } finally {
      setBusy(null)
    }
  }
  const shown = all ? list : list.slice(0, SHOWN)
  return (
    <section aria-labelledby="disrupt-title" className="rounded-2xl border border-amber-400/25 bg-amber-400/[0.07] px-4 py-3">
      <h2 id="disrupt-title" className="text-[13.5px] font-semibold text-amber-100">Heads-up for the days ahead</h2>
      <ul className="mt-2 space-y-2.5">
        {shown.map((x) => {
          const Icon = ICON[x.type] ?? CloudRain
          const tappable = owner && x.fix && x.fix.kind !== 'alternatives'
          return (
            <li key={x.id} className="text-[13px] text-ink-200">
              <p className="flex gap-2"><Icon className="mt-0.5 size-4 shrink-0 text-amber-300" aria-hidden /> <span>Day {x.day}: {x.text} <span className="text-ink-500">({x.source})</span></span></p>
              {x.fix && (
                <p className="mt-1 pl-6">
                  {tappable ? (
                    <button type="button" disabled={busy === x.id} onClick={() => void apply(x)} className="min-h-[32px] rounded-lg bg-amber-300/90 px-3 py-1 text-left text-[12.5px] font-semibold text-ink-950 hover:bg-amber-200 disabled:opacity-60">
                      {busy === x.id ? 'Applying…' : x.fix.text}
                    </button>
                  ) : (
                    <span className="text-[12.5px] text-ink-400">{x.fix.kind === 'alternatives' ? `${x.fix.text} Open the day in the plan editor and tap Indoor alternatives.` : x.fix.text}</span>
                  )}
                </p>
              )}
            </li>
          )
        })}
      </ul>
      {list.length > SHOWN && (
        <button type="button" className="mt-2 text-[12px] text-amber-200/80 hover:text-white" onClick={() => setAll((v) => !v)}>
          {all ? 'Show fewer' : `Show all ${list.length}`}
        </button>
      )}
    </section>
  )
}
