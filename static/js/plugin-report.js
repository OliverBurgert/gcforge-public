// Plugin run page (templates/plugins/run.html): copy and export helpers for
// the report blocks rendered by templates/plugins/_reports.html, plus the
// progress display of a background run.

function _gcfPluginRecords(sectionId) {
  var section = document.getElementById(sectionId);
  var el = section ? section.querySelector('script[type="application/json"]') : null;
  if (!el) return [];
  try { return JSON.parse(el.textContent) || []; } catch (e) { return []; }
}

function _gcfPluginColumns(records) {
  var cols = [];
  records.forEach(function (r) {
    Object.keys(r).forEach(function (k) { if (cols.indexOf(k) === -1) cols.push(k); });
  });
  return cols;
}

function _gcfPluginCsvCell(v) {
  var s = v == null ? '' : String(v);
  return /[",\n;]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

function _gcfPluginToText(records, sep, quote) {
  var cols = _gcfPluginColumns(records);
  var cell = quote ? _gcfPluginCsvCell : function (v) { return v == null ? '' : String(v).replace(/[\t\n]/g, ' '); };
  var lines = [cols.map(cell).join(sep)];
  records.forEach(function (r) {
    lines.push(cols.map(function (c) { return cell(r[c]); }).join(sep));
  });
  return lines.join('\n');
}

function _gcfPluginFlash(btn, ok) {
  if (!btn) return;
  var old = btn.textContent;
  btn.textContent = ok ? gettext('Copied') : gettext('Copy failed');
  setTimeout(function () { btn.textContent = old; }, 1500);
}

function _gcfPluginCopyText(text, btn) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(
      function () { _gcfPluginFlash(btn, true); },
      function () { _gcfPluginFlash(btn, false); }
    );
    return;
  }
  var ta = document.createElement('textarea');
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  var ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  document.body.removeChild(ta);
  _gcfPluginFlash(btn, ok);
}

function gcfPluginCopyTable(sectionId) {
  var text = _gcfPluginToText(_gcfPluginRecords(sectionId), '\t', false);
  _gcfPluginCopyText(text, window.event ? window.event.target : null);
}

function gcfPluginCopySource(sectionId) {
  var section = document.getElementById(sectionId);
  var src = section ? section.querySelector('.plugin-md-source') : null;
  _gcfPluginCopyText(src ? src.value : '', window.event ? window.event.target : null);
}

function gcfPluginExport(sectionId, fmt) {
  var records = _gcfPluginRecords(sectionId);
  var body, type, ext;
  if (fmt === 'json') {
    body = JSON.stringify(records, null, 2);
    type = 'application/json';
    ext = 'json';
  } else {
    body = '﻿' + _gcfPluginToText(records, ',', true);
    type = 'text/csv';
    ext = 'csv';
  }
  var blob = new Blob([body], { type: type + ';charset=utf-8' });
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'plugin-report.' + ext;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
}

// ── Background runs ─────────────────────────────────────────────────────────
// #plugin-task carries the task's status and cancel URLs; poll until the task
// ends, then open its stored result (task.result.url).

function _gcfPluginTaskEl() {
  return document.getElementById('plugin-task');
}

function _gcfPluginApplyStatus(el, info) {
  var bar = el.querySelector('.plugin-task-bar');
  var text = el.querySelector('.plugin-task-text');
  if (bar) bar.style.width = (info.progress_pct || 0) + '%';
  if (text && info.state === 'running') {
    var parts = [gettext('Running in the background…')];
    if (info.phase) parts.push(info.phase);
    if (info.total) parts.push(info.completed + '/' + info.total);
    text.textContent = parts.join(' ');
  }
  if (info.state === 'completed' || info.state === 'cancelled') {
    if (info.result && info.result.url) { window.location.href = info.result.url; return true; }
    if (text) text.textContent = info.state === 'cancelled' ? gettext('Cancelling…') : gettext('Done.');
    // A cancelled run stores its partial result once the plugin notices the
    // cancel; keep polling for a while until result.url appears.
    el._gcfWaits = (el._gcfWaits || 0) + 1;
    return info.state === 'completed' || el._gcfWaits > 30;
  }
  if (info.state === 'failed') {
    if (text) text.textContent = gettext('Failed: ') + (info.error || '');
    var resultUrl = el.dataset.resultUrl;
    if (resultUrl) window.location.href = resultUrl;
    return true;
  }
  return false;
}

function gcfPluginWatchTask() {
  var el = _gcfPluginTaskEl();
  if (!el) return;
  fetch(el.dataset.statusUrl, { headers: { 'Accept': 'application/json' } })
    .then(function (r) { return r.json(); })
    .then(function (info) {
      if (!_gcfPluginApplyStatus(el, info)) setTimeout(gcfPluginWatchTask, 1000);
    })
    .catch(function () { setTimeout(gcfPluginWatchTask, 3000); });
}

function gcfPluginCancelTask() {
  var el = _gcfPluginTaskEl();
  if (!el) return;
  var csrf = document.querySelector('[name=csrfmiddlewaretoken]');
  fetch(el.dataset.cancelUrl, { method: 'POST', headers: { 'X-CSRFToken': csrf ? csrf.value : '' } });
}

document.addEventListener('DOMContentLoaded', function () {
  if (_gcfPluginTaskEl()) gcfPluginWatchTask();
});
