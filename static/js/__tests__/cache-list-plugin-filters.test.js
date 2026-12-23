/**
 * Tests for the custom-filter dialog's Plugins tab in cache-list.js:
 * @filter plugin blocks ↔ {f: 'plugin.<name>', op: 'match', v: {...}} conditions
 * (docs/plugin-architecture.md §2a).
 */

import { describe, it, expect, beforeAll, beforeEach } from 'vitest'
import { readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const jsDir = resolve(__dirname, '..')

beforeAll(() => {
  globalThis.gettext = (s) => s
  globalThis.interpolate = (s) => s
  ;(0, eval)(readFileSync(resolve(jsDir, 'gcf-common.js'), 'utf8'))
  const code = readFileSync(resolve(jsDir, 'cache-list.js'), 'utf8')
  ;(0, eval)(code)
})

const BLOCK = `
  <form id="tabbed-filter-form">
    <input type="hidden" id="tfd-passthrough" value="">
    <div class="gcf-plugin-filter" data-field="plugin.name-twin">
      <input type="checkbox" class="gcf-pf-enable">
      <select class="gcf-pf-param" data-param="mode" data-type="choice" data-default="completes">
        <option value="completes" selected>a</option><option value="unfound_pair">b</option>
      </select>
      <input class="gcf-pf-param" data-param="min_km" data-type="float" data-default="1.0" value="1.0">
      <input type="checkbox" class="gcf-pf-param" data-param="include_oc" data-type="bool" data-default="">
    </div>
  </form>`

describe('Plugins tab', () => {
  beforeEach(() => { document.body.innerHTML = BLOCK })

  it('emits no condition while the plugin is not ticked', () => {
    const form = document.getElementById('tabbed-filter-form')
    expect(globalThis._gcfTabPluginConditions(form)).toEqual([])
  })

  it('emits a match condition with typed params', () => {
    const form = document.getElementById('tabbed-filter-form')
    form.querySelector('.gcf-pf-enable').checked = true
    form.querySelector('[data-param="min_km"]').value = '2.5'
    expect(globalThis._gcfTabPluginConditions(form)).toEqual([
      { f: 'plugin.name-twin', op: 'match', v: { mode: 'completes', min_km: 2.5, include_oc: false } },
    ])
  })

  it('round-trips through the active tree and restores defaults on reset', () => {
    const cond = { f: 'plugin.name-twin', op: 'match', v: { mode: 'unfound_pair', min_km: 3, include_oc: true } }
    globalThis._gcfTabbedFormFromTree({ g: 'and', c: [cond, { f: 'plugin.gone', op: 'match', v: {} }] })
    const form = document.getElementById('tabbed-filter-form')
    expect(globalThis._gcfTabPluginConditions(form)).toEqual([cond])
    // Unknown plugin conditions survive as passthrough.
    expect(JSON.parse(document.getElementById('tfd-passthrough').value)).toEqual([
      { f: 'plugin.gone', op: 'match', v: {} },
    ])
    expect(globalThis._gcfTabbedTabCounts().plugins).toBe(1)

    globalThis._gcfTabbedResetForm()
    expect(form.querySelector('.gcf-pf-enable').checked).toBe(false)
    expect(form.querySelector('[data-param="min_km"]').value).toBe('1.0')
    expect(form.querySelector('[data-param="mode"]').value).toBe('completes')
  })

  it('keeps a code-list snapshot as passthrough', () => {
    document.body.innerHTML = BLOCK.replace('<form id="tabbed-filter-form">',
      '<form id="tabbed-filter-form"><select name="code_op"><option value="in_list">in</option></select><input name="code_text">')
    const snap = { f: 'code', op: 'in_list', v: ['GC1', 'GC2'] }
    globalThis._gcfTabbedFormFromTree({ g: 'and', c: [snap] })
    expect(JSON.parse(document.getElementById('tfd-passthrough').value)).toEqual([snap])
  })
})
