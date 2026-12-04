import { describe, expect, it } from 'vitest'
import { packIdeas, packingWithPicks } from './Journey'

describe('pack while you wait', () => {
  it('suggests what this kind of place needs, the passport first when it is abroad', () => {
    expect(packIdeas({ tags: ['beach'], country: 'India' })).toContain('Sunscreen')
    expect(packIdeas({ tags: ['hills'], country: 'Nepal' })[0]).toBe('Passport and visa')
    expect(packIdeas({ tags: [] })).toHaveLength(5)
    expect(packIdeas({ tags: ['beach', 'hills', 'spiritual', 'heritage', 'nature'], country: 'Thailand' })).toHaveLength(8)
  })

  it('adds the picks to the trip packing list without repeating what it already has', () => {
    let n = 0
    const id = () => `id${++n}`
    const server = [{ id: 'p', title: 'Packing list', kind: 'packing', items: [{ id: 'a', text: 'Sunscreen (SPF 50)', done: false }] }, { id: 'd', title: 'Documents', items: [] }]
    const out = packingWithPicks(server, ['Sunscreen', 'Power bank'], id)
    expect(out[0].items.map((x) => x.text)).toEqual(['Sunscreen (SPF 50)', 'Power bank'])
    expect(out[0].items[1]).toMatchObject({ done: false, why: 'You picked it while your trip was planned' })
    expect(out[1].title).toBe('Documents')
    expect(packingWithPicks([], ['Gloves'], id)[0]).toMatchObject({ title: 'Packing list', kind: 'packing' })
  })
})
