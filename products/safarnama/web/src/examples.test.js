import { describe, expect, it } from 'vitest'
import { callKey, exampleApi, exampleSlug, recordTripApi } from './examples'

const snap = {
  trip: { id: 'example-test', title: 'A test trip' },
  calls: {
    [callKey('guide', [])]: { guide: { currency: 'INR' }, live: { enabled: false } },
    [callKey('discover', [{ group: 'stay', lat: 1, lng: 2 }])]: { places: [{ name: 'A stay' }] },
  },
}

describe('example trips', () => {
  it('reads an example slug only from example ids', () => {
    expect(exampleSlug('example-rishikesh')).toBe('rishikesh')
    expect(exampleSlug('eee6cd969ab2')).toBeNull()
    expect(exampleSlug('example-../x')).toBeNull()
    expect(exampleSlug(null)).toBeNull()
  })

  it('answers the calls the page made when it was recorded, with the same arguments', async () => {
    const api = exampleApi(snap)
    expect((await api.guide()).guide.currency).toBe('INR')
    expect((await api.discover({ group: 'stay', lat: 1, lng: 2 })).places[0].name).toBe('A stay')
  })

  it('hands out copies, so the page changing an answer leaves the snapshot alone', async () => {
    const api = exampleApi(snap)
    ;(await api.guide()).guide.currency = 'USD'
    expect((await api.guide()).guide.currency).toBe('INR')
  })

  it('refuses anything not in the snapshot, and every change, with a reason', async () => {
    const api = exampleApi(snap)
    await expect(api.discover({ group: 'food' })).rejects.toThrow(/example trip/)
    await expect(api.update({ title: 'x' })).rejects.toMatchObject({ status: 403 })
    expect(api.liveUrl()).toBeNull()
    expect(api.then).toBeUndefined() // never mistaken for a promise
  })

  it('records nothing outside development (or without the recorder switched on)', () => {
    const api = { get: () => Promise.resolve(1) }
    expect(recordTripApi(api)).toBe(api)
  })
})
