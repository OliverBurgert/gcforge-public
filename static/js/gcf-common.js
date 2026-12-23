// GCForge shared helpers, loaded by base.html before any page script and
// before map-loader.js (so its dynamically-injected scripts — cache-map.js,
// map-draw.js — see them too). Consolidates helpers that were previously
// duplicated per-file across static/js (see
// docs/architecture-review-2026-09-workplan.md WP-12's final commit).

// ── Split "lat lon" decimal degrees into two strings, or null ───────────────
// Either number may use a decimal comma, so a comma with no space after it only
// separates the pair when the first number already has a point: "48,5" is one
// number (and the start of typing "48,5123"), "48.5,9.1" and "48,5, 9,1" are two.
function _gcfSplitDecimalPair(s) {
  var num = '-?\\d+(?:[.,]\\d*)?';
  var m = s.trim().match(new RegExp('^(' + num + ')(?:\\s*;\\s*|\\s+,?\\s*|,\\s+)(' + num + ')$')) ||
          s.trim().match(new RegExp('^(-?\\d+\\.\\d*),(' + num + ')$'));
  if (!m) return null;
  var lat = parseFloat(m[1].replace(',', '.'));
  var lon = parseFloat(m[2].replace(',', '.'));
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  return [m[1], m[2]];
}


// ── Coordinate parsing (map search, route input, waypoint modal) ───────────

// Pasted coordinates often use look-alikes of the plain ° ' " symbols. Keep in
// sync with _DEGREE_SYMBOLS etc. in geocaches/geo/coords.py.
var _GCF_DEG = '°º˚';
var _GCF_MIN = "'′´`‘’ʼʹ";
var _GCF_SEC = _GCF_MIN + '"″“”˝';

// True when the text is evidently meant as coordinates (so a place-name lookup
// would be pointless), whether or not _gcfParseCoordinates can read it.
function _gcfLooksLikeCoordinates(input) {
  return new RegExp('\\d\\s*[' + _GCF_DEG + ']|^[NS]\\s*\\d+\\s+\\d', 'i').test(input.trim());
}

function _gcfParseDecimal(s) {
  return parseFloat(s.replace(',', '.'));
}

function _gcfParseCoordinates(input) {
  input = input.trim();

  // Decimal degrees: "48.858844, 2.294351" or "48.858844 2.294351"
  var ddPair = _gcfSplitDecimalPair(input);
  if (ddPair) {
    var lat = _gcfParseDecimal(ddPair[0]);
    var lon = _gcfParseDecimal(ddPair[1]);
    if (lat !== 0 || lon !== 0) {
      return { lat: lat, lon: lon };
    }
  }

  var num = '(\\d+(?:[.,]\\d*)?)';

  // DMS: N 48° 51' 31.8" E 002° 17' 39.7"
  var dmsMatch = input.match(new RegExp(
    '([NS])\\s*(\\d+)[' + _GCF_DEG + '\\s]+(\\d+)[' + _GCF_MIN + '\\s]+' + num + '[' + _GCF_SEC + ']*[\\s,;]+' +
    '([EW])\\s*(\\d+)[' + _GCF_DEG + '\\s]+(\\d+)[' + _GCF_MIN + '\\s]+' + num + '[' + _GCF_SEC + ']*', 'i'
  ));
  if (dmsMatch) {
    // 60 itself stays valid, as in parse_coordinate: rounding formatters can print it.
    if ([dmsMatch[3], dmsMatch[4], dmsMatch[7], dmsMatch[8]].some(function(x) { return _gcfParseDecimal(x) > 60; })) return null;
    var latD = parseInt(dmsMatch[2]) + parseInt(dmsMatch[3]) / 60 + _gcfParseDecimal(dmsMatch[4]) / 3600;
    var lonD = parseInt(dmsMatch[6]) + parseInt(dmsMatch[7]) / 60 + _gcfParseDecimal(dmsMatch[8]) / 3600;
    if (dmsMatch[1].toUpperCase() === 'S') latD = -latD;
    if (dmsMatch[5].toUpperCase() === 'W') lonD = -lonD;
    return { lat: latD, lon: lonD };
  }

  // DDM: N 48° 51.530 E 002° 17.661
  var ddmMatch = input.match(new RegExp(
    '([NS])\\s*(\\d+)[' + _GCF_DEG + '\\s]+' + num + '[' + _GCF_MIN + ']*[\\s,;]+' +
    '([EW])\\s*(\\d+)[' + _GCF_DEG + '\\s]+' + num + '[' + _GCF_MIN + ']*', 'i'
  ));
  if (ddmMatch) {
    if (_gcfParseDecimal(ddmMatch[3]) > 60 || _gcfParseDecimal(ddmMatch[6]) > 60) return null;
    var latD = parseInt(ddmMatch[2]) + _gcfParseDecimal(ddmMatch[3]) / 60;
    var lonD = parseInt(ddmMatch[5]) + _gcfParseDecimal(ddmMatch[6]) / 60;
    if (ddmMatch[1].toUpperCase() === 'S') latD = -latD;
    if (ddmMatch[4].toUpperCase() === 'W') lonD = -lonD;
    return { lat: latD, lon: lonD };
  }

  return null;
}

// ── HTML-escape a string for safe interpolation into innerHTML ──────────────
// Canonical variant: null/undefined-safe (not just falsy — so 0 stringifies
// to "0" rather than ""), escapes & < > " and ' (the broadest of the five
// near-identical copies this replaces).
function _gcfEsc(s) {
  if (s === null || s === undefined) return '';
  return String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// ── Format a distance in metres for a map tooltip/label ─────────────────────
// Two behaviours existed and are kept under distinct names rather than
// silently picking one:
//   _gcfFmtDistSafe  (was cache-detail-map.js's _gcfFmtDist) — returns '—'
//                    for non-finite input; whole metres below 1 km.
//   _gcfFmtDistRound (was map-draw.js's _gcfFmtDist) — no non-finite guard;
//                    rounds metres with Math.round instead of toFixed(0).
function _gcfFmtDistSafe(m) {
  if (!isFinite(m)) return '—';
  if (m < 1000) return m.toFixed(0) + ' m';
  return (m / 1000).toFixed(2) + ' km';
}

function _gcfFmtDistRound(m) {
  return m >= 1000 ? (m / 1000).toFixed(2) + ' km' : Math.round(m) + ' m';
}

// ── CSRF token for a fetch()/XHR call ────────────────────────────────────────
// Tries the page's csrfmiddlewaretoken input first (present on pages with a
// Django form), falls back to the csrftoken cookie (always present once the
// user has loaded any page).
function _gcfTbCsrf() {
  var input = document.querySelector('input[name=csrfmiddlewaretoken]');
  if (input && input.value) return input.value;
  var m = document.cookie.match(/csrftoken=([^;]+)/);
  return m ? m[1] : '';
}

// Report a client-side failure to the server so it lands in gcforge.log
// (Settings → Logs). Fire-and-forget; never throws.
function gcfLogClientError(source, message, detail) {
  try {
    fetch('/client-log/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': _gcfTbCsrf() },
      body: JSON.stringify({ source: source, message: message, detail: detail || '' }),
      keepalive: true,
    }).catch(function () {});
  } catch (e) { /* logging must never break the page */ }
}


// ── fx URL encoding (urlsafe-base64 of JSON, matches filtering/filter_expr.py) ─────────
// No zlib — keeps this a one-liner pair without bringing in pako.  Typical
// 4-leaf tree comes out around 300 bytes, well under URL limits.

function gcfEncodeFx(treeDict) {
  if (!treeDict || !treeDict.c || !treeDict.c.length) return '';
  var json = JSON.stringify(treeDict);
  var bytes = new TextEncoder().encode(json);
  var binary = '';
  for (var i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  // btoa → standard base64 → URL-safe by swapping +/= for -_·
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function gcfDecodeFx(s) {
  if (!s) return { g: 'and', c: [] };
  try {
    var b64 = s.replace(/-/g, '+').replace(/_/g, '/');
    while (b64.length % 4) b64 += '=';
    var binary = atob(b64);
    var bytes = new Uint8Array(binary.length);
    for (var i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch (e) {
    return { g: 'and', c: [] };
  }
}


// ── POST from a link ───────────────────────────────────────────────────────
// Links that start something (update, enrich, download) carry their URL in
// data-post-url and are submitted as a POST, so that merely opening a URL —
// from another website, say — can never trigger them.
function gcfPost(url) {
  var form = document.createElement('form');
  form.method = 'post';
  form.action = url;
  form.style.display = 'none';
  var input = document.createElement('input');
  input.type = 'hidden';
  input.name = 'csrfmiddlewaretoken';
  input.value = _gcfTbCsrf();
  form.appendChild(input);
  document.body.appendChild(form);
  form.submit();
}

document.addEventListener('click', function (evt) {
  var link = evt.target.closest && evt.target.closest('a[data-post-url]');
  if (!link) return;
  // An inline onclick that returned false (a declined confirm) already did this.
  if (evt.defaultPrevented) return;
  evt.preventDefault();
  gcfPost(link.dataset.postUrl);
});

// Coordinates as degrees + decimal minutes / + minutes + seconds. Rounded
// before splitting, so the last digit carries over instead of showing "60.000'".
function _gcfFmtCoordDMM(lat, lon, sep) {
  function fmt(deg, pos, neg) {
    var t = Math.round(Math.abs(deg) * 60000);
    return (deg >= 0 ? pos : neg) + ' ' + String(Math.floor(t / 60000)).padStart(2, '0') + '° ' +
           ((t % 60000) / 1000).toFixed(3).padStart(6, '0') + "'";
  }
  return fmt(lat, 'N', 'S') + (sep || ' ') + fmt(lon, 'E', 'W');
}

function _gcfFmtCoordDMS(lat, lon, sep) {
  function fmt(deg, pos, neg) {
    var t = Math.round(Math.abs(deg) * 36000);
    return (deg >= 0 ? pos : neg) + ' ' + String(Math.floor(t / 36000)).padStart(2, '0') + '° ' +
           String(Math.floor(t / 600) % 60).padStart(2, '0') + "' " +
           ((t % 600) / 10).toFixed(1).padStart(4, '0') + '"';
  }
  return fmt(lat, 'N', 'S') + (sep || ' ') + fmt(lon, 'E', 'W');
}

// A distance typed by the user; accepts "2,5" as well as "2.5". NaN if invalid.
function _gcfParseKm(input) {
  var s = String(input).trim().replace(',', '.');
  return /^\d*\.?\d+$/.test(s) ? parseFloat(s) : NaN;
}
