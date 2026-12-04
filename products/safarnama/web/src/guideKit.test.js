import { CloudRain, Snowflake, Sun } from 'lucide-react'
import { describe, expect, it } from 'vitest'
import { costsById, dayCost, fitsLevel, inPlan, levelFor, lightestDay, mergeStays, rangeText, sameStay, stayOrder, weatherIcon } from './guideKit'

describe('the trip guide helpers', () => {
  it('read a cost range the way people say it, always marked as an estimate', () => {
    expect(rangeText({ min: 1200, max: 2000 }, 'INR')).toBe('≈ ₹1.2k–2k')
    expect(rangeText({ min: 500, max: 500 }, 'INR', ' a person')).toBe('≈ ₹500 a person')
    expect(rangeText([0, 0], 'INR')).toBe('Free')
    expect(rangeText({ min: 0, max: 300 }, 'INR')).toBe('≈ ₹300')
  })

  it('add up what a day usually costs for the group, leaving meals to the food budget', () => {
    const costs = costsById({ stop_costs: [{ id: 'a', cost: { min: 100, max: 200 }, per: 'person' }, { id: 'b', cost: { min: 1500, max: 1500 }, per: 'group' }, { id: 'c', cost: { min: 0, max: 0 }, per: 'free' }, { id: 'm', cost: { min: 400, max: 600 }, per: 'person' }] })
    const day = { activities: [{ id: 'a', kind: 'outdoor' }, { id: 'b', kind: 'outdoor' }, { id: 'c', kind: 'indoor' }, { id: 'm', kind: 'food' }, { id: 'x', kind: 'outdoor' }] }
    expect(dayCost(day, costs, 3)).toEqual({ min: 1800, max: 2100 })
  })

  it('match mapped stays to a stay level, using stars only where they are mapped', () => {
    expect(fitsLevel({ category: 'guest house' }, 'budget')).toBe(true)
    expect(fitsLevel({ category: 'hotel', stars: 5 }, 'premium')).toBe(true)
    expect(fitsLevel({ category: 'hotel' }, 'premium')).toBe(false)
    expect(fitsLevel({ category: 'hotel' }, 'mid')).toBe(true)
  })

  it('know what is already planned, and suggest the lightest day for something new', () => {
    const trip = { days: [{ day: 1, activities: [{ name: 'Hadimba Temple' }, { name: 'Mall Road' }] }, { day: 2, activities: [{ name: 'Solang Valley' }] }] }
    expect(inPlan(trip, ' hadimba temple ')).toBe(true)
    expect(inPlan(trip, 'Jogini Falls')).toBe(false)
    const pinned = { days: [{ day: 1, activities: [{ name: 'Galtaji Temple (Monkey Temple)', lat: 26.9167, lng: 75.8584 }] }] }
    expect(inPlan(pinned, 'Galtaji (Monkey Temple)', { lat: 26.9172, lng: 75.8588 })).toBe(true) // ~70 m away
    expect(inPlan(pinned, 'Nahargarh Fort', { lat: 26.9374, lng: 75.8155 })).toBe(false)
    expect(lightestDay(trip)).toBe(2)
  })

  it('place a live price in a stay level from the guide’s room prices', () => {
    const tiers = { budget: { per_night: { min: 800, max: 2000 } }, mid: { per_night: { min: 3000, max: 6000 } }, premium: { per_night: { min: 9000, max: 15000 } } }
    expect(levelFor(1716, tiers)).toBe('budget')
    expect(levelFor(4500, tiers)).toBe('mid')
    expect(levelFor(7000, tiers)).toBe('premium')
    expect(levelFor(4500, {})).toBeNull()
  })

  it('show the weather as one icon', () => {
    expect(weatherIcon({ code: 0 })).toBe(Sun)
    expect(weatherIcon({ code: 63 })).toBe(CloudRain)
    expect(weatherIcon({ code: 73 })).toBe(Snowflake)
    expect(weatherIcon({ rain: 80 })).toBe(CloudRain)
    expect(weatherIcon(null)).toBeNull()
  })
})

describe('one list of places to stay', () => {
  const tiers = { budget: { per_night: { min: 1500, max: 3000 } }, mid: { per_night: { min: 3000, max: 7000 } }, premium: { per_night: { min: 9000, max: 20000 } } }
  const kalyan = { name: 'Hotel Kalyan', category: 'hotel', lat: 26.9124, lng: 75.7873, distance_m: 890, osm_id: 'n1' }
  const homestay = { name: 'Chitra Katha Homestay', category: 'guest house', lat: 26.9200, lng: 75.8000, distance_m: 400, osm_id: 'n2' }
  const liveKalyan = { id: 'lp1', name: 'Kalyan Hotel & Resort', lat: 26.9126, lng: 75.7871, per_night: 2500, total: 5000 }
  const liveOther = { id: 'lp2', name: 'Atithi Guest House', lat: 26.9150, lng: 75.7900, per_night: 4500, total: 9000 }

  it('puts a live price on the mapped place it belongs to, by name and position', () => {
    expect(sameStay(kalyan, liveKalyan)).toBe(true)
    expect(sameStay(kalyan, { ...liveKalyan, lat: 26.95 })).toBe(false) // same name, 4 km away: another place
    expect(sameStay(homestay, liveOther)).toBe(false) // "Guest House" alone names no place
  })

  it('keeps every mapped place, adds hotels only the price search knows, bookable ones first', () => {
    const list = mergeStays([kalyan, homestay], [liveOther, liveKalyan], { lat: 26.912, lng: 75.787 }, tiers)
    expect(list).toHaveLength(3)
    expect(list.find((x) => x.name === 'Hotel Kalyan').live.id).toBe('lp1')
    expect(list.find((x) => x.name === 'Hotel Kalyan').level).toBe('budget')
    const added = list.find((x) => x.key === 'live-lp2')
    expect(added.level).toBe('mid')
    expect(added.distance_m).toBeGreaterThan(0)
    expect([...list].sort(stayOrder('budget')).map((x) => x.name)).toEqual(['Hotel Kalyan', 'Atithi Guest House', 'Chitra Katha Homestay'])
    // at the mid level, the mid-level hotel comes first even though it costs more
    expect([...list].sort(stayOrder('mid')).map((x) => x.name)).toEqual(['Atithi Guest House', 'Hotel Kalyan', 'Chitra Katha Homestay'])
  })
})
