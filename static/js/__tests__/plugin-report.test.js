/**
 * Smoke tests for static/js/plugin-report.js (plugin report page).
 */

import { describe, it, expect, beforeAll } from 'vitest'
import { readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const jsDir = resolve(__dirname, '..')

beforeAll(() => {
  globalThis.gettext = (s) => s
  const code = readFileSync(resolve(jsDir, 'plugin-report.js'), 'utf8')
  ;(0, eval)(code)
})

describe('plugin-report.js top-level functions', () => {
  const names = ['gcfPluginCopyTable', 'gcfPluginCopySource', 'gcfPluginExport', 'gcfPluginWatchTask', 'gcfPluginCancelTask']
  it.each(names)('%s is a function', (name) => {
    expect(typeof globalThis[name]).toBe('function')
  })
})

describe('table text conversion', () => {
  it('reads the embedded records and renders TSV and CSV', () => {
    document.body.innerHTML = `
      <section id="report-1">
        <script type="application/json">[{"Code":"GC1","Name":"A, \\"quoted\\""},{"Code":"GC2","Name":"B"}]</script>
      </section>`
    const records = globalThis._gcfPluginRecords('report-1')
    expect(records).toHaveLength(2)
    expect(globalThis._gcfPluginToText(records, '\t', false)).toBe('Code\tName\nGC1\tA, "quoted"\nGC2\tB')
    expect(globalThis._gcfPluginToText(records, ',', true)).toBe('Code,Name\nGC1,"A, ""quoted"""\nGC2,B')
  })

  it('returns no records when the section is missing', () => {
    document.body.innerHTML = ''
    expect(globalThis._gcfPluginRecords('nope')).toEqual([])
  })
})

describe('background task status', () => {
  const card = () => {
    document.body.innerHTML = `
      <div id="plugin-task" data-result-url="/plugins/result/tool/x/">
        <span class="plugin-task-text"></span><div class="plugin-task-bar"></div>
      </div>`
    return document.getElementById('plugin-task')
  }

  it('shows progress while running and keeps polling', () => {
    const el = card()
    const done = globalThis._gcfPluginApplyStatus(el, { state: 'running', progress_pct: 40, phase: 'half', completed: 2, total: 5 })
    expect(done).toBe(false)
    expect(el.querySelector('.plugin-task-bar').style.width).toBe('40%')
    expect(el.querySelector('.plugin-task-text').textContent).toContain('half 2/5')
  })

  it('stops and reports on failure', () => {
    const el = card()
    delete el.dataset.resultUrl
    expect(globalThis._gcfPluginApplyStatus(el, { state: 'failed', error: 'boom' })).toBe(true)
    expect(el.querySelector('.plugin-task-text').textContent).toContain('boom')
  })

  it('keeps polling a cancelled run until its result is stored', () => {
    const el = card()
    expect(globalThis._gcfPluginApplyStatus(el, { state: 'cancelled', result: null })).toBe(false)
  })
})
