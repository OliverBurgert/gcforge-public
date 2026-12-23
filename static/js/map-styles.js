// ── GCForge map tile styles ─────────────────────────────────────────────────
//
// Shared MapLibre style definitions used by every map in the app
// (main list-view map, cache detail map, locations / reference-point map).
//
// The three styles map to the same three layer-switcher buttons everywhere:
//   street  — OpenFreeMap Liberty (vector)
//   outdoor — OpenTopoMap (raster)
//   aerial  — Esri World Imagery (raster)
//   transit — OPNVKarte by memomaps.de (raster, public transport emphasis)
//
// Overlays (GCF_OVERLAYS, gcfApplyOverlay) are transparent raster layers drawn
// on top of any base style but below GCForge's own data layers.

// Redirect MapLibre glyph requests to our self-hosted fonts endpoint.
// The Liberty style's CDN (tiles.openfreemap.org/fonts) is unreliable;
// we serve the same PBF files from Django at /fonts/{fontstack}/{range}.pbf.
function gcfMapTransformRequest(url, resourceType) {
  if (resourceType === 'Glyphs') {
    var m = url.match(/\/fonts\/([^/]+)\/(\d+-\d+)\.pbf/);
    if (m) {
      return { url: window.location.origin + '/fonts/' + m[1] + '/' + m[2] + '.pbf' };
    }
  }
}

// Sources that hold our own data rather than the base map.
// ('gcf-offline-<id>' is a base map: the downloaded tiles.)
var _GCF_DATA_SOURCE_RE = /^(gcf-(?!offline-)|detail-|tb-|ghost-|offline-bbox|mapbox-gl-draw-)/;

// Switch the base map but keep our own layers: a plain map.setStyle() drops
// every source and layer that was added at runtime, drawn shapes included.
function gcfSetMapStyle(map, style) {
  map.setStyle(style, {
    transformStyle: function(prev, next) {
      if (!prev) return next;
      var sources = Object.assign({}, next.sources);
      Object.keys(prev.sources).forEach(function(id) {
        if (_GCF_DATA_SOURCE_RE.test(id) && !sources[id]) sources[id] = prev.sources[id];
      });
      var present = {};
      next.layers.forEach(function(l) { present[l.id] = true; });
      var kept = prev.layers.filter(function(l) {
        return l.source && _GCF_DATA_SOURCE_RE.test(l.source) && !present[l.id];
      });
      return Object.assign({}, next, {
        glyphs: next.glyphs || window.location.origin + '/fonts/{fontstack}/{range}.pbf',
        sources: sources,
        layers: next.layers.concat(kept)
      });
    }
  });
}

// Run fn once sources and layers can be added. Not isStyleLoaded(): that is
// also false while tiles are loading, and the 'load' event fires only once.
function gcfWhenStyleReady(map, fn) {
  if (map.getStyle()) fn();
  else map.once('style.load', fn);
}

// Suppress "Image X could not be loaded" console warnings for POI sprite icons
// that are referenced by the Liberty vector style but not present in its sprite.
// A transparent 1×1 placeholder is added so MapLibre stops complaining.
function gcfSuppressMissingImages(map) {
  map.on('styleimagemissing', function(e) {
    // Skip our own generated image IDs — those are added by icon-generation code
    // and must not get a placeholder (which would block the real addImage call).
    var id = e.id;
    if (id.indexOf('i-') === 0 || id.indexOf('wp-') === 0 ||
        id.indexOf('gcf-') === 0 || id.indexOf('corrected-') === 0 ||
        id.indexOf('detail-') === 0) { return; }
    if (!map.hasImage(id)) {
      map.addImage(id, { width: 1, height: 1, data: new Uint8ClampedArray(4) });
    }
  });
}

var GCF_STYLES = {
  street: 'https://tiles.openfreemap.org/styles/liberty',
  outdoor: {
    version: 8,
    name: 'OpenTopoMap',
    sources: {
      'opentopomap': {
        type: 'raster',
        tiles: [
          'https://a.tile.opentopomap.org/{z}/{x}/{y}.png',
          'https://b.tile.opentopomap.org/{z}/{x}/{y}.png',
          'https://c.tile.opentopomap.org/{z}/{x}/{y}.png'
        ],
        tileSize: 256,
        maxzoom: 17,
        attribution: '&copy; <a href="https://opentopomap.org">OpenTopoMap</a> (<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC-BY-SA</a>), &copy; <a href="https://www.openstreetmap.org/copyright">OSM</a>'
      }
    },
    layers: [{
      id: 'opentopomap-layer',
      type: 'raster',
      source: 'opentopomap',
      minzoom: 0,
      maxzoom: 17
    }]
  },
  transit: {
    version: 8,
    name: 'OPNVKarte',
    sources: {
      'oepnvkarte': {
        type: 'raster',
        // memomaps.de sends no CORS header; fetched via our same-origin proxy
        tiles: [window.location.origin + '/tiles/oepnv/{z}/{x}/{y}.png'],
        tileSize: 256,
        maxzoom: 18,
        attribution: 'Map &copy; <a href="https://memomaps.de/">memomaps.de</a> (<a href="https://creativecommons.org/licenses/by-sa/2.0/">CC-BY-SA</a>), map data &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
      }
    },
    layers: [{
      id: 'oepnvkarte-layer',
      type: 'raster',
      source: 'oepnvkarte',
      minzoom: 0,
      maxzoom: 18
    }]
  },
  aerial: {
    version: 8,
    name: 'Esri World Imagery',
    sources: {
      'esri-imagery': {
        type: 'raster',
        tiles: [
          'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
        ],
        tileSize: 256,
        attribution: '&copy; Esri, Maxar, Earthstar Geographics',
        maxzoom: 19
      }
    },
    layers: [{
      id: 'esri-imagery-layer',
      type: 'raster',
      source: 'esri-imagery',
      minzoom: 0,
      maxzoom: 19
    }]
  }
};

// OpenRailwayMap drawing styles. The id is the tile path segment.
var GCF_OVERLAYS = {
  railway:        'standard',
  maxspeed:       'maxspeed',
  signals:        'signals',
  electrification: 'electrification'
};

var GCF_OVERLAY_SOURCE = 'gcf-overlay-src';
var GCF_OVERLAY_LAYER = 'gcf-overlay-layer';

// Add (or replace / remove, for an empty or unknown id) the transparent
// overlay on `map`. Must be called while the style is loaded. The layer is
// inserted below the first GCForge data layer ('gcf-*') so markers, boundaries
// and circles stay on top.
function gcfApplyOverlay(map, overlayId) {
  if (map.getLayer(GCF_OVERLAY_LAYER)) map.removeLayer(GCF_OVERLAY_LAYER);
  if (map.getSource(GCF_OVERLAY_SOURCE)) map.removeSource(GCF_OVERLAY_SOURCE);
  var tileStyle = GCF_OVERLAYS[overlayId];
  if (!tileStyle) return;

  var beforeId;
  var layers = map.getStyle().layers || [];
  for (var i = 0; i < layers.length; i++) {
    if (layers[i].id.indexOf('gcf-') === 0) { beforeId = layers[i].id; break; }
  }

  map.addSource(GCF_OVERLAY_SOURCE, {
    type: 'raster',
    tiles: ['a', 'b', 'c'].map(function(s) {
      return 'https://' + s + '.tiles.openrailwaymap.org/' + tileStyle + '/{z}/{x}/{y}.png';
    }),
    tileSize: 256,
    maxzoom: 19,
    attribution: '&copy; <a href="https://www.openrailwaymap.org/">OpenRailwayMap</a> (<a href="https://creativecommons.org/licenses/by-sa/2.0/">CC-BY-SA</a>), map data &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
  });
  map.addLayer({ id: GCF_OVERLAY_LAYER, type: 'raster', source: GCF_OVERLAY_SOURCE }, beforeId);
}
