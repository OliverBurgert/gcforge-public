/** Switching the base map must not lose what is drawn on it (map-styles.js). */

import { describe, it, expect, beforeAll, vi } from 'vitest'
import { readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

const jsDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')

beforeAll(() => {
  ;(0, eval)(readFileSync(resolve(jsDir, 'map-styles.js'), 'utf8'))
})

describe('gcfSetMapStyle', () => {
  function transform(prev, next) {
    const map = { setStyle: vi.fn() }
    gcfSetMapStyle(map, next)
    return map.setStyle.mock.calls[0][1].transformStyle(prev, next)
  }
  const layer = (id, source) => ({ id, type: 'line', source })

  it('keeps our layers and replaces the base map', () => {
    const out = transform(
      {
        sources: { 'gcf-offline-1': {}, 'gcf-markers': { data: 1 }, 'mapbox-gl-draw-cold': {}, 'tb-track': {} },
        layers: [layer('old', 'gcf-offline-1'), layer('m', 'gcf-markers'), layer('d', 'mapbox-gl-draw-cold'), layer('t', 'tb-track')],
      },
      { version: 8, sources: { base: {} }, layers: [layer('new', 'base')] }
    )
    expect(Object.keys(out.sources)).toEqual(['base', 'gcf-markers', 'mapbox-gl-draw-cold', 'tb-track'])
    expect(out.layers.map((l) => l.id)).toEqual(['new', 'm', 'd', 't'])
    expect(out.glyphs).toContain('/fonts/')
  })

  it('takes the first style as it is', () => {
    const next = { version: 8, sources: {}, layers: [] }
    expect(transform(undefined, next)).toBe(next)
  })
})

describe('gcfWhenStyleReady', () => {
  it('does not wait for tiles, only for the style', () => {
    const fn = vi.fn()
    gcfWhenStyleReady({ getStyle: () => ({}), isStyleLoaded: () => false }, fn)
    expect(fn).toHaveBeenCalled()
  })

  it('waits when there is no style yet', () => {
    const map = { getStyle: () => undefined, once: vi.fn() }
    const fn = vi.fn()
    gcfWhenStyleReady(map, fn)
    expect(fn).not.toHaveBeenCalled()
    expect(map.once).toHaveBeenCalledWith('style.load', fn)
  })
})
