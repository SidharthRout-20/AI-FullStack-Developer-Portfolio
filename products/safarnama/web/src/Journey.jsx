/**
 * While Safarnaama works: the wait becomes part of the trip.
 *
 *   JourneyLoader – while the itinerary is planned (30–60 s): a plane flies the route from where you start to the
 *                   destination, moving with the planner's real progress; each finished step lands as a passport
 *                   stamp carrying its real result ("Jaipur, India", "20 activities across 3 days", "18/20 places
 *                   pinned"); and "pack while you wait": tap what you'll need and it drops into the suitcase. Those
 *                   items go onto the trip's packing list when the trip opens (packingWithPicks).
 *   CostDraft     – while the guide works out the costs: a receipt prints line by line, its figures blurred (never a
 *                   number to read before the real ones arrive).
 *
 * Nothing here is invented: the stamps are the stream's own steps, the elapsed time is real, and when a plan takes
 * longer than usual it says why. Motion follows the reduced-motion setting (MotionConfig reducedMotion="user").
 */
import { Check, CloudSun, Luggage, Map as MapIcon, MapPin, MessageSquareText, Plane, Route, ScrollText, UtensilsCrossed } from 'lucide-react'
import { AnimatePresence, motion, MotionConfig, useMotionValueEvent, useSpring } from 'motion/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { cardColour } from './skin'

/** The planner's steps, in the order the server sends them (service.plan), as stamps. */
const STAMPS = [
  { id: 'understand', label: 'Request read', icon: MessageSquareText },
  { id: 'geocode', label: 'On the map', icon: MapPin },
  { id: 'weather', label: 'Forecast', icon: CloudSun },
  { id: 'plan', label: 'Itinerary drafted', icon: ScrollText },
  { id: 'map', label: 'Places pinned', icon: MapIcon },
  { id: 'meals', label: 'Meals', icon: UtensilsCrossed },
  { id: 'wellbeing', label: 'Routes timed', icon: Route },
]
const ORDER = STAMPS.map((s) => s.id)

// Things people forget, by the kind of place (choices.js tags) and whether the trip crosses a border.
const PACK = {
  always: ['Phone charger', 'Power bank', 'Your medicines', 'Some cash', 'ID and tickets'],
  beach: ['Sunscreen', 'Swimwear', 'Flip-flops', 'Sunglasses'],
  hills: ['Warm jacket', 'Walking shoes', 'Lip balm', 'Thermals'],
  snow: ['Thermals', 'Gloves', 'Warm jacket'],
  spiritual: ['Clothes covering shoulders and knees', 'Socks for temples'],
  heritage: ['Comfortable walking shoes', 'A hat'],
  nature: ['Insect repellent', 'Reusable water bottle'],
  abroad: ['Passport and visa', 'Travel adapter', 'Travel insurance papers'],
}

/** Up to eight things worth remembering for this destination. */
export function packIdeas(dest) {
  const tags = dest?.tags ?? []
  const abroad = dest?.country && !/^india$/i.test(dest.country)
  const pool = [...(abroad ? PACK.abroad : []), ...tags.flatMap((t) => PACK[t] ?? []), ...PACK.always]
  return [...new Set(pool)].slice(0, 8)
}

/**
 * The trip's packing list with the traveller's picks in it: the server's list (forecast, length, party) first, then
 * each pick it doesn't already cover. Returns the checklists to save.
 */
export function packingWithPicks(checklists = [], picks = [], id = () => Math.random().toString(36).slice(2, 10)) {
  const lists = [...checklists]
  let i = lists.findIndex((c) => c.kind === 'packing')
  if (i < 0) {
    lists.unshift({ id: id(), title: 'Packing list', kind: 'packing', items: [] })
    i = 0
  }
  const have = lists[i].items.map((x) => x.text.toLowerCase())
  const add = picks.filter((p) => !have.some((h) => h.includes(p.toLowerCase()) || p.toLowerCase().includes(h)))
  lists[i] = { ...lists[i], items: [...lists[i].items, ...add.map((text) => ({ id: id(), text, done: false, why: 'You picked it while your trip was planned' }))] }
  return lists
}

function useElapsed(running) {
  const [s, setS] = useState(0)
  useEffect(() => {
    if (!running) return
    const t0 = Date.now()
    const id = window.setInterval(() => setS(Math.round((Date.now() - t0) / 1000)), 500)
    return () => window.clearInterval(id)
  }, [running])
  return s
}

/** The flight: a dashed route, the flown part drawn in, the plane on it. Progress 0–1, eased with a spring. */
function Flight({ progress, from, to }) {
  const path = useRef(null)
  const p = useSpring(0, { stiffness: 40, damping: 18 })
  const [at, setAt] = useState({ x: 40, y: 118, angle: -40 })
  useEffect(() => void p.set(Math.min(1, Math.max(0, progress))), [p, progress])
  useMotionValueEvent(p, 'change', (v) => {
    const el = path.current
    if (!el) return
    const len = el.getTotalLength()
    const a = el.getPointAtLength(len * v)
    const b = el.getPointAtLength(Math.min(len, len * v + 1))
    setAt({ x: a.x, y: a.y, angle: (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI })
  })
  const d = 'M 40 118 C 170 6, 400 6, 520 100'
  return (
    <svg viewBox="0 0 560 150" className="h-auto w-full" role="img" aria-label={`Flying from ${from} to ${to}`}>
      <defs>
        <linearGradient id="sn-trail" x1="0" x2="1">
          <stop offset="0" stopColor="var(--pa-1)" />
          <stop offset="1" stopColor="var(--pa-3)" />
        </linearGradient>
      </defs>
      {[[90, 38, 0], [300, 22, 1], [440, 52, 2]].map(([x, y, i]) => (
        <g key={i} className="sn-cloud" style={{ animationDelay: `${i * -6}s` }} opacity="0.5">
          <ellipse cx={x} cy={y} rx="26" ry="9" fill="currentColor" opacity="0.12" />
          <ellipse cx={x + 14} cy={y - 6} rx="14" ry="8" fill="currentColor" opacity="0.12" />
        </g>
      ))}
      <path ref={path} d={d} fill="none" stroke="currentColor" strokeOpacity="0.22" strokeWidth="2" strokeDasharray="5 7" />
      <motion.path d={d} fill="none" stroke="url(#sn-trail)" strokeWidth="3.5" strokeLinecap="round" style={{ pathLength: p }} />
      <circle cx="40" cy="118" r="6" fill="currentColor" opacity="0.6" />
      <text x="40" y="142" textAnchor="middle" className="fill-current text-[12px] font-semibold opacity-70">{from}</text>
      <g transform="translate(520 100)">
        <circle r="14" fill="var(--pa-2)" opacity="0.18" className="sn-pulse" />
        <path d="M0 -16 C -8 -16 -12 -10 -12 -5 C -12 3 0 12 0 12 C 0 12 12 3 12 -5 C 12 -10 8 -16 0 -16 Z" fill="var(--pa-2)" transform="translate(0 -4)" />
        <circle cy="-9" r="4" fill="#fff" />
      </g>
      <text x="520" y="142" textAnchor="middle" className="fill-current text-[12px] font-semibold">{to}</text>
      <g transform={`translate(${at.x} ${at.y}) rotate(${at.angle + 45})`}>
        <circle r="15" fill="var(--color-ink-900, #fff)" opacity="0.9" />
        <Plane x="-9" y="-9" width="18" height="18" strokeWidth="2.2" />
      </g>
    </svg>
  )
}

function Stamp({ stamp, detail, i }) {
  const Icon = stamp.icon
  const tilt = [-4, 3, -2, 4, -3, 2, -1][i % 7]
  return (
    <motion.li
      initial={{ opacity: 0, scale: 1.7, rotate: tilt - 12 }}
      animate={{ opacity: 1, scale: 1, rotate: tilt }}
      transition={{ type: 'spring', stiffness: 520, damping: 16 }}
      className="sn-stamp rounded-xl px-3 py-2"
      style={cardColour(i)}
    >
      <p className="flex items-center gap-1.5 text-[10.5px] font-bold tracking-[0.14em] uppercase"><Icon className="size-3.5" /> {stamp.label}</p>
      <p className="mt-0.5 line-clamp-2 text-[12px] leading-snug font-medium opacity-90">{detail}</p>
    </motion.li>
  )
}

/** Tap what you'll need: it flies into the suitcase (a shared layout animation) and goes onto the packing list. */
function PackWhileYouWait({ ideas, packed, setPacked }) {
  const toggle = (item) => setPacked((p) => (p.includes(item) ? p.filter((x) => x !== item) : [...p, item]))
  return (
    <div className="rounded-2xl border border-white/[0.07] p-4">
      <p className="text-[13.5px] font-semibold text-white">Pack while you wait</p>
      <p className="text-[12px] text-ink-400">Tap what you'll need; it goes onto this trip's packing list.</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
        <ul className="flex flex-wrap gap-1.5">
          {ideas.filter((x) => !packed.includes(x)).map((item) => (
            <motion.li key={item} layoutId={`pack-${item}`}>
              <button type="button" onClick={() => toggle(item)} className="chip">{item}</button>
            </motion.li>
          ))}
          {ideas.every((x) => packed.includes(x)) && <li className="text-[12px] text-ink-400">All packed. Nice.</li>}
        </ul>
        <motion.div key={packed.length} initial={{ rotate: 0 }} animate={packed.length ? { rotate: [0, -4, 3, 0], y: [0, -3, 0] } : {}} transition={{ duration: 0.45 }}
          className="relative mx-auto w-44 rounded-2xl border-2 border-current/30 p-2 pt-4 text-white">
          <span className="absolute -top-2.5 left-1/2 h-3 w-12 -translate-x-1/2 rounded-t-lg border-2 border-b-0 border-current/30" aria-hidden />
          <p className="flex items-center justify-center gap-1 text-[11px] font-semibold opacity-70"><Luggage className="size-3.5" /> {packed.length ? `${packed.length} packed` : 'Your bag'}</p>
          <ul className="mt-1.5 flex min-h-10 flex-wrap justify-center gap-1">
            {packed.map((item) => (
              <motion.li key={item} layoutId={`pack-${item}`}>
                <button type="button" onClick={() => toggle(item)} className="pc-chip !px-2 !py-0.5 text-[11px]" title="Take it out">
                  <Check className="size-3" /> {item}
                </button>
              </motion.li>
            ))}
          </ul>
        </motion.div>
      </div>
    </div>
  )
}

/** The planning wait: the flight, the stamps, the suitcase, and honest timing. */
export function JourneyLoader({ steps, busy, title, from, to, subtitle, ideas = [], packed = [], setPacked }) {
  const elapsed = useElapsed(busy)
  const done = useMemo(() => steps.filter((s) => s.done && ORDER.includes(s.name)), [steps])
  // Between steps the plane keeps creeping toward the next stamp, so it never looks stuck on a slow step.
  const sinceLast = useSinceChange(done.length, busy)
  const creep = busy ? (1 - Math.exp(-sinceLast / 14)) * 0.85 : 1
  const progress = Math.min(1, (done.length + (done.length < ORDER.length ? creep : 0)) / ORDER.length)
  const latest = done.at(-1)
  // Once the place is on the map, the route ends where the trip really goes ("Pakistan" → "Islamabad").
  const placed = (done.find((s) => s.name === 'geocode')?.detail ?? '').split(/[,(;]/)[0].trim()
  return (
    <MotionConfig reducedMotion="user">
      <div className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="text-[13px] text-ink-400">Planning</p>
            <h2 className="pc-head mt-0.5 text-2xl font-semibold tracking-tight text-white">{title ?? to}</h2>
            {subtitle && <p className="mt-0.5 text-[13px] text-ink-400">{subtitle}</p>}
          </div>
          <p className="text-[12.5px] text-ink-400 tabular-nums" aria-hidden>{Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, '0')}</p>
        </div>
        <div className="text-ink-300"><Flight progress={progress} from={from || 'You'} to={placed || to} /></div>
        <p className="sr-only" aria-live="polite">{latest ? `${STAMPS.find((s) => s.id === latest.name)?.label}: ${latest.detail}` : 'Reading your request'}</p>
        <ol className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <AnimatePresence initial={false}>
            {done.map((s, i) => <Stamp key={s.name} stamp={STAMPS.find((x) => x.id === s.name)} detail={s.detail} i={i} />)}
          </AnimatePresence>
          {busy && done.length < ORDER.length && (
            <li className="flex items-center rounded-xl border border-dashed border-white/[0.12] px-3 py-2 text-[11.5px] text-ink-400">
              <span className="sn-dots">{STAMPS[done.length]?.label ?? 'Finishing'}</span>
            </li>
          )}
        </ol>
        {busy && elapsed > 75 && (
          <p className="text-[12.5px] text-ink-400">Taking longer than usual: far-off or less-known places need more map lookups, and the free model is busy at times. Still working.</p>
        )}
        {setPacked && ideas.length > 0 && <PackWhileYouWait ideas={ideas} packed={packed} setPacked={setPacked} />}
      </div>
    </MotionConfig>
  )
}

/** Seconds since `value` last changed (ticks while `running`). */
function useSinceChange(value, running) {
  const [now, setNow] = useState(() => Date.now())
  const [mark, setMark] = useState(() => ({ value, at: Date.now() }))
  if (mark.value !== value) setMark({ value, at: now }) // a new step: start counting again
  useEffect(() => {
    if (!running) return
    const id = window.setInterval(() => setNow(Date.now()), 400)
    return () => window.clearInterval(id)
  }, [running])
  return Math.max(0, (now - mark.at) / 1000)
}

const LINES = ['Stay', 'Food', 'Getting around', 'Things to do', 'Getting there']

/** While the guide is written: a receipt prints, its figures still rolling (decorative; the real ones follow). */
export function CostDraft({ month }) {
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const id = window.setInterval(() => setTick((n) => n + 1), 110)
    return () => window.clearInterval(id)
  }, [])
  const shown = Math.min(LINES.length, 1 + Math.floor(tick / 9))
  return (
    <MotionConfig reducedMotion="user">
      <section className="pc-card p-5 sm:p-6" style={cardColour(2)} aria-busy="true">
        <p className="pc-head text-[13px] tracking-[0.1em]">What it'll likely cost</p>
        <p className="mt-1 text-[15px] font-semibold">Adding up your trip{month ? ` for ${month}` : ''}: stays, food, getting around and things to do…</p>
        <div className="sn-receipt mt-4 max-w-md rounded-xl px-4 py-3" aria-hidden>
          {LINES.slice(0, shown).map((label, i) => (
            <motion.p key={label} initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} className="flex items-baseline gap-2 font-mono text-[13px]">
              <span>{label}</span>
              <span className="flex-1 border-b border-dotted border-current/40" />
              {/* blurred on purpose: still being worked out, never a figure to read */}
              <span className="tabular-nums blur-[3.5px] select-none">₹{String(((tick + i * 13) * 7919 + i * 104729) % 90000 + 10000).replace(/(\d+)(\d{3})$/, '$1,$2')}</span>
            </motion.p>
          ))}
          <p className="mt-2 h-1 overflow-hidden rounded-full bg-current/10"><span className="sn-printing block h-full w-1/3 rounded-full bg-current/50" /></p>
        </div>
      </section>
    </MotionConfig>
  )
}
