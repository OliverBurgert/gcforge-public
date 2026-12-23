/** Preview / sync polling on the map (map-fetch.js). */

import { describe, it, expect, beforeAll, beforeEach, afterEach, vi } from 'vitest'
import { readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

const jsDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')

beforeAll(() => {
  globalThis.gettext = (s) => s
  globalThis.ngettext = (a, b, n) => (n === 1 ? a : b)
  globalThis.interpolate = (s) => s
  globalThis.gcfMap = null
  ;(0, eval)(readFileSync(resolve(jsDir, 'map-draw.js'), 'utf8'))
  ;(0, eval)(readFileSync(resolve(jsDir, 'map-fetch.js'), 'utf8'))
})

beforeEach(() => {
  vi.useFakeTimers()
  document.body.innerHTML = '<div id="bar"></div><div id="phase"></div>'
})
afterEach(() => vi.useRealTimers())

const answer = (status, body) => ({ ok: status < 400, status, json: async () => body })

describe('_gcfPollTasks', () => {
  it('counts every task once, even when answers are slow', async () => {
    globalThis.fetch = vi.fn(
      () => new Promise((r) => setTimeout(() => r(answer(200, { state: 'completed' })), 10000))
    )
    const done = vi.fn()
    _gcfPollTasks(['a', 'b'], 'bar', 'phase', done)
    await vi.advanceTimersByTimeAsync(30000)
    expect(done).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('ends when the task is gone', async () => {
    globalThis.fetch = vi.fn(async () => answer(404, { error: 'not found' }))
    const done = vi.fn()
    _gcfPollTasks(['a'], 'bar', 'phase', done)
    await vi.advanceTimersByTimeAsync(5000)
    expect(done.mock.calls[0][0].a.state).toBe('failed')
  })

  it('survives a short interruption and gives up on a long one', async () => {
    globalThis.fetch = vi.fn(async () => { throw new Error('offline') })
    const done = vi.fn()
    _gcfPollTasks(['a'], 'bar', 'phase', done)
    await vi.advanceTimersByTimeAsync(4000)
    expect(done).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(10000)
    expect(done.mock.calls[0][0].a.error).toBe('offline')
  })
})

describe('gcfRegionsToGeo', () => {
  it('writes every kind of shape', () => {
    expect(
      gcfRegionsToGeo([
        { type: 'rect', bbox: [1, 2, 3, 4] },
        { type: 'al_circle', center: [1, 2], radius_m: 5 },
        { type: 'polygon', coordinates: [[1, 2], [3, 4], [5, 6], [1, 2]] },
        { type: 'corridor', path: [[1, 2], [3, 4]], width_m: 500 },
      ])
    ).toBe(
      'rect:1.000000,2.000000,3.000000,4.000000' +
        '|polygon:1.000000,2.000000,3.000000,4.000000,5.000000,6.000000' +
        '|corridor:500:1.000000,2.000000,3.000000,4.000000'
    )
  })
})
