/* Live Map world copies, adapted from APS world-geometry.js. Longitudes are only
   shifted for rendering; flight, airport and API coordinates remain canonical. */
function worldLongitude(lon) { return ((lon + 180) % 360 + 360) % 360 - 180; }
function worldNearest(lon, anchor) { return anchor + worldLongitude(lon - anchor); }
function worldExtent(points) {
  let west = Infinity, east = -Infinity;
  for (const [, lon] of points) { west = Math.min(west, lon); east = Math.max(east, lon); }
  return { west, east };
}
function worldOffsets(west, east, frame, nearest = false) {
  if (!Number.isFinite(west) || !Number.isFinite(east)) return [];
  const first = Math.ceil((frame.west - east) / 360), last = Math.floor((frame.east - west) / 360);
  if (first > last && nearest) return [360 * Math.round((frame.center - (west + east) / 2) / 360)];
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => (first + i) * 360);
}
function worldFitBounds(points, anchor) {
  if (!points.length) return null;
  const lons = points.map(p => worldLongitude(p[1])).sort((a, b) => a - b);
  let gap = -1, start = lons[0], south = 90, north = -90;
  for (let i = 0; i < lons.length; i++) {
    const next = lons[i + 1] ?? lons[0] + 360;
    if (next - lons[i] > gap) { gap = next - lons[i]; start = next; }
  }
  for (const [lat] of points) { south = Math.min(south, lat); north = Math.max(north, lat); }
  const width = 360 - gap, west = worldNearest(start + width / 2, anchor) - width / 2;
  return [[south, west], [north, west + width]];
}
function worldShiftPath(points, offset) { return points.map(([lat, lon]) => [lat, lon + offset]); }
function worldLine(points, create) { return { ...worldExtent(points), create: offset => create(worldShiftPath(points, offset)), nearest: true }; }
function worldPoint(lat, lon, create) { return { west: lon, east: lon, create: offset => create([lat, lon + offset]), nearest: true }; }

function enableLiveWorld(map) {
  const callbacks = new Set();
  let pending = 0;
  const frame = () => {
    const b = map.getBounds().pad(.12);
    return { west: b.getWest(), east: b.getEast(), center: map.getCenter().lng };
  };
  const refresh = () => {
    if (!map._loaded || !mapIsActive(map)) return;
    const visible = L.bounds(map.containerPointToLayerPoint([0, 0]), map.containerPointToLayerPoint(map.getSize()));
    // As in APS, expand clipped Leaflet renderers while the user is dragging.
    map.eachLayer(layer => {
      if (layer instanceof L.Renderer && layer._bounds && !layer._bounds.contains(visible)) layer._update();
    });
    const f = frame();
    callbacks.forEach(callback => callback(f));
  };
  const schedule = () => { if (!pending) pending = requestAnimationFrame(() => { pending = 0; refresh(); }); };
  const finish = () => { cancelAnimationFrame(pending); pending = 0; refresh(); };
  map.on("move", schedule).on("moveend resize", finish);
  map.once("unload", () => { cancelAnimationFrame(pending); callbacks.clear(); });
  map.liveWorld = { frame, callbacks, refresh };
}

// Each logical item owns only its needed world-copy layers. Panning changes the
// copies, not the live data, selection, lists, counters or polling cadence.
function worldCopyLayer(map, group) {
  let entries = [];
  const refresh = frame => {
    for (const entry of entries) {
      const offsets = new Set(worldOffsets(entry.west, entry.east, frame, entry.nearest));
      for (const [offset, layer] of entry.layers) if (!offsets.has(offset)) { group.removeLayer(layer); entry.layers.delete(offset); }
      for (const offset of offsets) if (!entry.layers.has(offset)) {
        const layer = entry.create(offset); group.addLayer(layer); entry.layers.set(offset, layer);
      }
    }
  };
  map.liveWorld.callbacks.add(refresh);
  return {
    replace(items) {
      group.clearLayers();
      entries = items.map(item => ({ ...item, layers: new Map() }));
      if (map._loaded) refresh(map.liveWorld.frame());
    },
    close() { map.liveWorld.callbacks.delete(refresh); group.clearLayers(); entries = []; }
  };
}

// GeoJSON zone polygons and line strings may cross the antimeridian; preserve
// their rings, holes and properties rather than drawing across the whole map.
function worldZoneGeometry(geometry, anchor) {
  const path = (points, near) => {
    let previous = near;
    return points.map(([lon, lat, ...rest]) => {
      const adjusted = previous == null ? lon : worldNearest(lon, previous);
      previous = adjusted;
      return [adjusted, lat, ...rest];
    });
  };
  const polygon = rings => rings.map(ring => path(ring, rings[0]?.[0]?.[0] ?? anchor));
  const c = geometry.coordinates;
  const converters = { Point: () => c, MultiPoint: () => c, LineString: () => path(c, anchor),
    MultiLineString: () => c.map(line => path(line, anchor)), Polygon: () => polygon(c), MultiPolygon: () => c.map(polygon) };
  if (geometry.type === "GeometryCollection") return { ...geometry, geometries: geometry.geometries.map(g => worldZoneGeometry(g, anchor)) };
  return { ...geometry, coordinates: converters[geometry.type]?.() ?? c };
}
