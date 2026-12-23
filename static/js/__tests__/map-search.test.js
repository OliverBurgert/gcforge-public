/**
 * Tests for coordinate recognition in the map search box (map-search.js).
 * Symbol handling mirrors parse_coordinate in geocaches/geo/coords.py.
 */

import { describe, it, expect, beforeAll, beforeEach, afterEach, vi } from 'vitest'
import { readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const jsDir = resolve(__dirname, '..')

beforeAll(() => {
  globalThis.gettext = (s) => s
  ;(0, eval)(readFileSync(resolve(jsDir, 'gcf-common.js'), 'utf8'))
  ;(0, eval)(readFileSync(resolve(jsDir, 'map-search.js'), 'utf8'))
})

describe('_gcfParseCoordinates', () => {
  it.each(["'", '′', '´', '`', '‘', '’', 'ʼ', 'ʹ'])(
    'reads DDM with minute symbol %s',
    (sym) => {
      const c = _gcfParseCoordinates(`N 52° 18.720${sym} E 9° 48.962${sym}`)
      expect(c.lat).toBeCloseTo(52.312, 5)
      expect(c.lon).toBeCloseTo(9.81603, 4)
    }
  )

  it.each(['"', '″', '”', '“', '˝', "''", '´´', '′′'])(
    'reads DMS with second symbol %s',
    (sym) => {
      const c = _gcfParseCoordinates(`N 48° 18′ 11.34${sym} E 8° 58′ 52.6${sym}`)
      expect(c.lat).toBeCloseTo(48.30315, 5)
      expect(c.lon).toBeCloseTo(8.98128, 4)
    }
  )

  it.each(['º', '˚'])('reads DDM with degree symbol %s', (sym) => {
    expect(_gcfParseCoordinates(`N 52${sym} 18.720' E 9${sym} 48.962'`).lat).toBeCloseTo(52.312, 5)
  })

  it('reads a comma between latitude and longitude', () => {
    expect(_gcfParseCoordinates("S 52° 18.720', W 9° 48.962'")).toEqual({
      lat: expect.closeTo(-52.312, 5),
      lon: expect.closeTo(-9.81603, 4),
    })
  })

  it('still reads decimal degrees', () => {
    expect(_gcfParseCoordinates('48.858844, 2.294351')).toEqual({ lat: 48.858844, lon: 2.294351 })
  })

  it('reads decimal commas in every format', () => {
    expect(_gcfParseCoordinates('48,5, 9,25')).toEqual({ lat: 48.5, lon: 9.25 })
    expect(_gcfParseCoordinates('48,5 9,25')).toEqual({ lat: 48.5, lon: 9.25 })
    expect(_gcfParseCoordinates("N 48° 18,189' E 8° 58,876'").lat).toBeCloseTo(48.30315, 5)
    expect(_gcfParseCoordinates("N 48° 18' 11,34\" E 8° 58' 52,6\"").lat).toBeCloseTo(48.30315, 5)
  })

  it('does not read a lone decimal comma as a pair', () => {
    expect(_gcfParseCoordinates('48,5')).toBeNull()
  })

  it('still reads a comma-separated pair without a space', () => {
    expect(_gcfParseCoordinates('48.5,9.25')).toEqual({ lat: 48.5, lon: 9.25 })
  })

  it('rejects impossible minutes and seconds', () => {
    expect(_gcfParseCoordinates("N 48° 75.5' E 8° 58.8'")).toBeNull()
    expect(_gcfParseCoordinates("N 48° 18.1' E 8° 60.1'")).toBeNull()
    expect(_gcfParseCoordinates("N 48° 18' 61\" E 8° 58' 52\"")).toBeNull()
    expect(_gcfParseCoordinates("N 48° 75' 11\" E 8° 58' 52\"")).toBeNull()
  })

  it('treats exactly 60 minutes as the next degree', () => {
    expect(_gcfParseCoordinates("N 48° 60.000' E 8° 58.8'").lat).toBeCloseTo(49, 5)
  })

  it('does not read local hemisphere letters', () => {
    expect(_gcfParseCoordinates("N 48° 18.189' O 8° 58.876'")).toBeNull()
  })

  it('returns null for a place name', () => {
    expect(_gcfParseCoordinates('Hannover')).toBeNull()
  })
})

describe('map search box', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    document.body.innerHTML =
      '<div id="map-search-box"><input id="map-search-input">' +
      '<div id="map-search-results" style="display:none"></div></div>'
    globalThis.fetch = vi.fn(() => Promise.resolve({ json: () => [] }))
    gcfSearchInit()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  function type(value) {
    const input = document.getElementById('map-search-input')
    input.value = value
    input.dispatchEvent(new Event('input'))
    vi.advanceTimersByTime(800)
  }

  it('warns about unreadable coordinates instead of searching for them', () => {
    type('N 52° 18.720 E')
    const results = document.getElementById('map-search-results')
    expect(results.style.display).toBe('block')
    expect(results.textContent).toContain('Coordinates not recognized')
    expect(globalThis.fetch).not.toHaveBeenCalled()
  })

  it('warns about impossible minutes', () => {
    type("N 48° 75.5' E 8° 58.8'")
    expect(document.getElementById('map-search-results').textContent).toContain('Coordinates not recognized')
  })

  it('still looks up place names', () => {
    type('Hannover')
    expect(document.getElementById('map-search-results').style.display).toBe('none')
    expect(globalThis.fetch).toHaveBeenCalledOnce()
  })

  it('still looks up names that start with a compass letter and a number', () => {
    type('E 45')
    expect(globalThis.fetch).toHaveBeenCalledOnce()
  })
})
