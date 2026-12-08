/**
 * Example trips: real planner output saved as snapshots, so anyone can open a whole trip instantly, without waiting for
 * the AI (and without using the free AI tier everyone shares).
 *
 * How a snapshot is made (scripts/record-example.mjs): the planner plans the trip on a local server, the trip page is
 * opened with the dev-only recorder on (`recordTripApi` below), every fold is opened, and each answer the page read
 * from the server is saved under its call (`guide:[]`, `discover:[{"group":"stay",…}]`). Opening the example replays
 * those answers. Nothing is written by hand; owner and share keys are removed; live hotel prices are never kept
 * (they'd be stale). Each example says when it was planned.
 */
import { ApiError } from '@appcore/web/http'

/** The examples, in the order they're offered. `slug` names the snapshot file in ./examples. */
export const EXAMPLE_TRIPS = [
  { slug: 'rishikesh', place: 'Rishikesh', line: '3 days for 4 friends from Delhi: rafting at Shivpuri, cafés and the Ganga aarti' },
  { slug: 'jaipur', place: 'Jaipur', line: '2 days for a family of 4 from Mumbai: Amber Fort, Nahargarh and street food' },
  { slug: 'kerala', place: 'Munnar & Alleppey', line: '5 days for two from Bengaluru: tea hills, then a houseboat' },
  { slug: 'tokyo', place: 'Tokyo', line: '5 days for two from Kolkata: temples, food halls and day trips' },
]

const files = import.meta.glob('./examples/*.json')
export const exampleSlug = (tripId) => (/^example-([a-z-]+)$/.exec(tripId ?? '') ?? [])[1] ?? null
/** Only the examples whose snapshot exists (one can be listed before it's recorded). */
export const availableExamples = () => EXAMPLE_TRIPS.filter((e) => files[`./examples/${e.slug}.json`])

export async function loadExample(slug) {
  const load = files[`./examples/${slug}.json`]
  return load ? (await load()).default : null
}

export const callKey = (name, args) => `${name}:${JSON.stringify(args ?? [])}`
const NOT_IN_EXAMPLE = "This is an example trip, so this part isn't saved with it. Plan your own trip to use it."

/** A trip API that answers from the snapshot. Reading anything the snapshot lacks, or changing anything, says why. */
export function exampleApi(snap) {
  const copy = (v) => (typeof structuredClone === 'function' ? structuredClone(v) : JSON.parse(JSON.stringify(v)))
  return new Proxy(
    {},
    {
      get(_, name) {
        if (name === 'liveUrl') return () => null
        if (typeof name !== 'string' || name === 'then') return undefined
        return (...args) => {
          const key = callKey(name, args)
          if (key in snap.calls) return Promise.resolve(copy(snap.calls[key]))
          return Promise.reject(new ApiError(NOT_IN_EXAMPLE, 403))
        }
      },
    },
  )
}

/** Dev only: wrap a trip API so every answer the page reads is kept in `window.__snRecord` (see the header). */
export function recordTripApi(api) {
  if (!import.meta.env.DEV || typeof window === 'undefined' || !window.__snRecord) return api
  const out = {}
  for (const [name, fn] of Object.entries(api)) {
    out[name] =
      typeof fn !== 'function' || ['liveUrl', 'downloadFile', 'uploadFile'].includes(name)
        ? fn
        : (...args) =>
            fn(...args).then((v) => {
              window.__snRecord[callKey(name, args)] = v
              return v
            })
  }
  return out
}
