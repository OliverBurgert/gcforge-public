// ── GCForge Map Search — coordinate parsing + Nominatim geocoding ─────────────
//
// Depends on: cache-map.js (gcfMap), MapLibre GL JS (maplibregl)

var _gcfSearchTimer = null;
var _gcfSearchPin = null;

function gcfSearchInit() {
  var input = document.getElementById('map-search-input');
  if (!input) return;

  input.addEventListener('input', function() {
    var val = input.value.trim();
    _gcfSearchClearResults();
    if (_gcfSearchTimer) clearTimeout(_gcfSearchTimer);
    if (!val) return;

    // Try coordinate parsing immediately
    var coords = _gcfParseCoordinates(val);
    if (coords) {
      _gcfSearchFlyTo(coords.lat, coords.lon, val);
      return;
    }

    // Nominatim geocoding with 800ms debounce (respects ~1 req/s policy)
    _gcfSearchTimer = setTimeout(function() {
      if (_gcfLooksLikeCoordinates(val)) {
        _gcfShowSearchHint(gettext("Coordinates not recognized. Try: N 48° 18.189' E 8° 58.876' or 48.30315, 8.98127"));
      } else {
        _gcfNominatimSearch(val);
      }
    }, 800);
  });

  input.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') {
      input.value = '';
      _gcfSearchClearResults();
    }
  });

  document.addEventListener('click', function(e) {
    var box = document.getElementById('map-search-box');
    if (box && !box.contains(e.target)) _gcfSearchClearResults();
  });
}

// ── Nominatim ─────────────────────────────────────────────────────────────────

function _gcfNominatimSearch(query) {
  var params = new URLSearchParams({ q: query, format: 'json', limit: 5 });
  // Browser provides a User-Agent automatically; Referer comes from the page origin
  fetch('https://nominatim.openstreetmap.org/search?' + params)
    .then(function(r) { return r.json(); })
    .then(function(results) {
      // The answer may be for something typed earlier.
      var input = document.getElementById('map-search-input');
      if (input && input.value.trim() !== query) return;
      _gcfShowSearchResults(results);
    })
    .catch(function() {});
}

function _gcfShowSearchResults(results) {
  var container = document.getElementById('map-search-results');
  if (!container) return;
  container.innerHTML = '';

  if (!results || !results.length) {
    container.style.display = 'none';
    return;
  }

  results.forEach(function(r) {
    var item = document.createElement('button');
    item.className = 'map-search-result-item';
    item.textContent = r.display_name;
    item.title = r.display_name;
    item.onclick = function() {
      _gcfSearchFlyTo(parseFloat(r.lat), parseFloat(r.lon), r.display_name);
      var input = document.getElementById('map-search-input');
      if (input) input.value = r.display_name.split(',')[0];
      container.style.display = 'none';
    };
    container.appendChild(item);
  });
  container.style.display = 'block';
}

function _gcfShowSearchHint(text) {
  var container = document.getElementById('map-search-results');
  if (!container) return;
  container.innerHTML = '';
  var hint = document.createElement('div');
  hint.className = 'px-2 py-1 small text-warning-emphasis';
  hint.textContent = text;
  container.appendChild(hint);
  container.style.display = 'block';
}

function _gcfSearchClearResults() {
  var container = document.getElementById('map-search-results');
  if (container) container.style.display = 'none';
}

function _gcfSearchFlyTo(lat, lon, label) {
  if (!gcfMap) return;
  gcfMap.flyTo({ center: [lon, lat], zoom: 14 });

  if (_gcfSearchPin) {
    _gcfSearchPin.remove();
    _gcfSearchPin = null;
  }
  _gcfSearchPin = new maplibregl.Marker({ color: '#dc3545' })
    .setLngLat([lon, lat])
    .setPopup(new maplibregl.Popup({ offset: 12 }).setText(label))
    .addTo(gcfMap);
}
