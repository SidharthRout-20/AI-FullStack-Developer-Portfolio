import { describe, expect, it } from 'vitest'
import { stayLevelFor } from './QuickPlan'

describe('stayLevelFor', () => {
  it('maps a tapped spending level to the stay level the cost card uses', () => {
    // 2 people, 3 days: Easy 9k, Comfortable 21k, Treat 48k
    expect(stayLevelFor(9000, 3, 2)).toBe('budget')
    expect(stayLevelFor('21000', 3, 2)).toBe('mid')
    expect(stayLevelFor(48000, 3, 2)).toBe('premium')
  })
  it('leaves a number typed by hand to the budget alone', () => {
    expect(stayLevelFor(25000, 3, 2)).toBeNull()
    expect(stayLevelFor('', 3, 2)).toBeNull()
  })
})
