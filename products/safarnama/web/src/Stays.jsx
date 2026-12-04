/**
 * Places to stay, for the guide's "Where you'll stay" (Guidebook.jsx): the booking sites with the dates already in,
 * and one list of real places to stay near where the days happen (StayFinder), with live prices put on them when
 * asked. A star rating is shown only where one is mapped or the hotel's own.
 */
import { BadgeCheck, BedDouble, Bookmark, BookmarkCheck, ExternalLink, FlaskConical, MapPin, Star } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { errorText } from '@appcore/web/http'
import { ErrorNote, Spinner } from '@appcore/web/ui'
import { bookingLinks, googleHotels } from './booking'
import { destinationInfo } from './choices'
import { placeToSaved, safeLink, stopsCentre } from './logic'
import { shortMoney, wholeMoney } from './money'
import { fitsLevel, LEVELS, mergeStays, stayOrder } from './guideKit'

const KINDS = [
  { id: 'all', label: 'All', match: () => true },
  { id: 'homely', label: 'Homestays & guest houses', match: (p) => ['guest house', 'apartment', 'chalet', 'alpine hut'].includes(p.category) },
  { id: 'hostel', label: 'Hostels', match: (p) => p.category === 'hostel' },
  { id: 'hotel', label: 'Hotels', match: (p) => ['hotel', 'motel'].includes(p.category) },
]
const KIND_LABEL = { hotel: 'Hotel', 'guest house': 'Guest house', hostel: 'Hostel', motel: 'Motel', apartment: 'Apartment', chalet: 'Chalet', 'alpine hut': 'Mountain hut' }
const km = (m) => (m < 1000 ? `${m} m` : `${(m / 1000).toFixed(1)} km`)

/** The booking sites for this destination, dates and guests filled in (the stay group of the booking hand-offs). */
export function StayLinks({ place, adults }) {
  const links = bookingLinks({ place, adults, info: destinationInfo(place.name) }).find((g) => g.id === 'stay')?.items ?? []
  return (
    <div className="mt-4 flex flex-wrap gap-2">
      {links.map((l) => (
        <a key={l.provider} href={l.url} target="_blank" rel="noopener noreferrer" className="pc-pill inline-flex items-center gap-1.5 rounded-full px-3.5 py-2 text-[12.5px] font-semibold">
          <ExternalLink className="size-3.5" /> {l.label}
        </a>
      ))}
      <p className="w-full text-[11.5px] opacity-75">Google opens with your dates filled in (set the guests there); on the others, check the dates once you're there. Nothing is booked until you confirm on their site.</p>
    </div>
  )
}

/**
 * Places to stay, one list. The places on the map near where your days happen (OpenStreetMap: free, and it knows the
 * small homestays and guest houses booking sites miss), filtered to the stay level chosen. "Show live prices" asks
 * LiteAPI (Nuitee) once for these dates and guests: each price lands on the place it belongs to (matched by name and
 * position), hotels only the price search knows are added, and bookable places come first. One search per tap (cached
 * on the server for 30 minutes), never on page load: each search counts against the provider's search-to-booking
 * ratio. With a sandbox key the prices are test prices, and the list says so. Any place can be shortlisted for the
 * trip pack.
 */
export function StayFinder({ trip, api, dest, destIndex, window: w, tier, tiers, live, setNote }) {
  const [res, setRes] = useState(null)
  const [error, setError] = useState(null)
  const [kind, setKind] = useState('all')
  const [everyLevel, setEveryLevel] = useState(false)
  const [saved, setSaved] = useState(() => new Set())
  const [prices, setPrices] = useState(null)
  const [busy, setBusy] = useState(false)
  const [more, setMore] = useState(false)
  const centre = useMemo(() => stopsCentre(trip, dest), [trip, dest])
  useEffect(() => {
    let alive = true
    Promise.all([api.discover({ group: 'stay', lat: centre.lat, lng: centre.lng }), api.places().catch(() => [])])
      .then(([r, places]) => {
        if (!alive) return
        setRes(r)
        setSaved(new Set(places.filter((p) => p.group === 'stay').map((p) => p.osm_id ?? p.name.toLowerCase())))
      })
      .catch((e) => alive && setError(errorText(e)))
    return () => {
      alive = false
    }
  }, [api, centre.lat, centre.lng])
  const loadPrices = async () => {
    setBusy(true)
    setError(null)
    try {
      setPrices(await api.liveStays(destIndex))
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const all = useMemo(() => mergeStays(res?.places ?? [], prices?.hotels ?? [], centre, tiers), [res, prices, centre, tiers])
  const fits = (p) => (p.live ? p.level === tier : fitsLevel(p, tier))
  // The chosen level's places, plus every place with a live price (bookable is the most useful thing to show).
  const pool = everyLevel || !all.some(fits) ? all : all.filter((p) => fits(p) || p.live)
  const counts = Object.fromEntries(KINDS.map((k) => [k.id, pool.filter(k.match).length]))
  const listed = pool.filter(KINDS.find((k) => k.id === kind).match).sort(stayOrder(tier))
  const shown = more ? listed.slice(0, 30) : listed.slice(0, 9)
  const bookable = all.filter((p) => p.live).length
  const label = LEVELS.find((l) => l.id === tier)?.label
  const canPrice = live?.enabled && w.nights > 0
  const save = async (p) => {
    try {
      await api.savePlace(placeToSaved(p, dest.id))
      setSaved((s) => new Set(s).add(p.osm_id ?? p.name.toLowerCase()))
      setNote(`${p.name} is on your shortlist; it goes into the trip pack.`)
    } catch (e) {
      setError(errorText(e))
    }
  }
  return (
    <section className="ui-card rounded-2xl border border-white/[0.07] p-4 sm:p-5" aria-label="Places to stay">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="pc-head flex items-center gap-2 text-[20px] text-white"><BedDouble className="size-5" /> Places to stay</h3>
          <p className="mt-1 text-[12.5px] text-ink-400">
            Near where your days happen{prices ? ` · ${prices.nights} night${prices.nights === 1 ? '' : 's'}, ${prices.people} guest${prices.people === 1 ? '' : 's'} in ${prices.rooms} room${prices.rooms === 1 ? '' : 's'}` : ''}.
            {bookable > 0 ? ` ${bookable} bookable with a price for your dates.` : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {live?.sandbox && (prices || canPrice) && <span className="pc-chip ring-1 ring-current"><FlaskConical className="size-3.5" /> Test prices (sandbox)</span>}
          {canPrice && !prices && (
            <button type="button" disabled={busy} onClick={() => void loadPrices()} className="pc-pill inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-[13px] font-semibold disabled:opacity-60">
              <BadgeCheck className="size-4" /> {busy ? 'Checking prices for your dates…' : 'Show live prices for your dates'}
            </button>
          )}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Which places">
        {KINDS.filter((k) => k.id === 'all' || counts[k.id] > 0).map((k) => (
          <button key={k.id} type="button" aria-pressed={kind === k.id} onClick={() => setKind(k.id)} className={`chip ${kind === k.id ? 'pa-on' : ''}`}>{k.label} <span className="tabular-nums opacity-70">{counts[k.id]}</span></button>
        ))}
        {label && all.some(fits) && all.some((p) => !fits(p)) && (
          <button type="button" aria-pressed={everyLevel} onClick={() => setEveryLevel((v) => !v)} className={`chip ${everyLevel ? 'pa-on' : ''}`}>
            {everyLevel ? 'Every level' : `${label} only · show every level`}
          </button>
        )}
      </div>
      <ErrorNote message={error} />
      {!res && !error && <div className="mt-3"><Spinner label="Finding places to stay near your plan…" /></div>}
      {res && listed.length === 0 && <p className="mt-3 text-[13px] text-ink-400">No places to stay are mapped here yet. The booking sites above list many more{canPrice && !prices ? ', and live prices may find some' : ''}.</p>}
      <ul className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((p) => {
          const isSaved = saved.has(p.osm_id ?? p.name.toLowerCase())
          const h = p.live
          return (
            <li key={p.key} className="flex flex-col overflow-hidden rounded-2xl border border-white/[0.07]">
              {h && (h.photo ? <img src={h.photo} alt={p.name} loading="lazy" decoding="async" referrerPolicy="no-referrer" className="h-32 w-full object-cover" /> : <div className="grid h-32 place-items-center bg-white/[0.04]"><BedDouble className="size-8 text-ink-500" /></div>)}
              <div className="flex flex-1 flex-col p-3.5">
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="text-[14.5px] leading-tight font-semibold text-white">{p.name}</p>
                    <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] text-ink-400">
                      <span>{KIND_LABEL[p.category] ?? 'Stay'}{p.distance_m != null ? ` · ${km(p.distance_m)} from your plan` : ''}</span>
                      {(h?.stars || p.stars) > 0 && <span className="inline-flex items-center gap-0.5"><Star className="size-3" /> {h?.stars || p.stars}-star{h ? '' : ' (as mapped)'}</span>}
                      {h?.rating != null && <span>Guests {h.rating}/10{h.reviews ? ` (${h.reviews})` : ''}</span>}
                      {p.level && <span className="font-semibold text-ink-200">{LEVELS.find((l) => l.id === p.level)?.label}</span>}
                    </p>
                    {h && <p className="mt-0.5 text-[12px] text-ink-400">{[h.board, h.refundable ? 'Free cancellation' : 'Non-refundable'].filter(Boolean).join(' · ')}</p>}
                  </div>
                  <button type="button" aria-label={isSaved ? `${p.name} is shortlisted` : `Shortlist ${p.name}`} aria-pressed={isSaved} disabled={isSaved} onClick={() => void save(p)}
                    className={`grid size-8 shrink-0 place-items-center rounded-full ${isSaved ? 'bg-[var(--pc-1)] text-[var(--pc-on-1)]' : 'pc-round'}`}>
                    {isSaved ? <BookmarkCheck className="size-4" /> : <Bookmark className="size-4" />}
                  </button>
                </div>
                {h ? (
                  <div className="mt-auto flex items-end justify-between gap-2 pt-3">
                    <p>
                      <span className="pc-head block text-[22px] leading-none text-white">{wholeMoney(h.total, h.currency)}</span>
                      <span className="text-[11.5px] text-ink-400">{shortMoney(h.per_night, h.currency)} a night, all rooms</span>
                    </p>
                    {h.book_url ? (
                      <a href={h.book_url} target="_blank" rel="noopener noreferrer" className="pc-pill inline-flex items-center gap-1 rounded-full px-3.5 py-2 text-[12.5px] font-semibold"><ExternalLink className="size-3.5" /> Book</a>
                    ) : (
                      <a href={googleHotels(p.name, { checkin: prices.checkin, checkout: prices.checkout })} target="_blank" rel="noopener noreferrer" className="chip"><ExternalLink className="size-3" /> Check on Google</a>
                    )}
                  </div>
                ) : (
                  <div className="mt-auto flex flex-wrap gap-1.5 pt-2.5">
                    <a className="chip" href={googleHotels(`${p.name}, ${dest.name}`, { checkin: w.checkin, checkout: w.checkout })} target="_blank" rel="noopener noreferrer"><ExternalLink className="size-3" /> Prices and reviews</a>
                    {p.lat != null && <a className="chip" href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${p.lat},${p.lng}`)}`} target="_blank" rel="noopener noreferrer"><MapPin className="size-3" /> Map</a>}
                    {safeLink(p.website) && <a className="chip" href={p.website} target="_blank" rel="noopener noreferrer">Website</a>}
                  </div>
                )}
              </div>
            </li>
          )
        })}
      </ul>
      {listed.length > shown.length && <button type="button" className="chip mt-3" onClick={() => setMore(true)}>Show {Math.min(30, listed.length) - shown.length} more</button>}
      <p className="mt-3 text-[11.5px] text-ink-500">
        Places from OpenStreetMap contributors; prices, ratings and photos{prices ? ` as of ${new Date(prices.fetched_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''} from LiteAPI by Nuitee{prices?.sandbox ? ' (sandbox: real hotels, test prices)' : ''}.
        {' '}Places without a price: "Prices and reviews" opens Google with your dates. Rooms and prices change until you book; you book on the booking site, never here.
        {prices && !prices.booking_site ? ' Booking opens here once the booking site is connected.' : ''}
      </p>
    </section>
  )
}
