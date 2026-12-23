/** Firefox 162 squeezes an SVG without width/height when drawing it on a canvas. */

import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../../icons/cgeo')

describe('map icon files', () => {
  it.each(['types', 'waypoints'])('%s have an explicit size', (dir) => {
    const missing = readdirSync(resolve(root, dir))
      .filter((f) => f.endsWith('.svg'))
      .filter((f) => !/<svg[^>]*\swidth="[\d.]+"[^>]*\sheight="[\d.]+"/.test(readFileSync(resolve(root, dir, f), 'utf8')))
    expect(missing).toEqual([])
  })
})
