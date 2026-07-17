/* ==========================================================================
   route_page.js — full-page route planner.

   Real road routing: the backend proxies OSRM, so this page gets true road
   geometry, real driving distance/duration, alternative ways (when they exist),
   and a true shortest stop order (TSP). Straight-line only ever appears as a
   clearly-labelled fallback when the routing engine is unreachable.
   ========================================================================== */
'use strict';

const API = '';
const $ = id => document.getElementById(id);
const esc = s => (s == null ? '' : String(s)).replace(/[&<>"']/g,
  m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

const S = { token: localStorage.getItem('gop.token') || null, sites: [], wps: [], routes: [], picked: 0 };
let map, routeLayer, pinLayer;

/* ---------------- toast ---------------- */
let toastT;
function toast(msg, bad = false) {
  $('toastMsg').innerHTML = msg;
  const t = $('toast');
  t.classList.toggle('bad', bad);
  t.classList.add('show');
  clearTimeout(toastT);
  toastT = setTimeout(() => t.classList.remove('show'), 5000);
}

/* ---------------- api (with refresh, same as the main app) ---------------- */
let refreshing = null;
async function tryRefresh() {
  if (!refreshing) {
    refreshing = (async () => {
      try {
        const r = await fetch(API + '/api/auth/refresh', { method: 'POST' });
        if (!r.ok) return false;
        const d = await r.json();
        S.token = d.access_token;
        localStorage.setItem('gop.token', S.token);
        return true;
      } catch { return false; }
    })();
  }
  const ok = await refreshing; refreshing = null; return ok;
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (S.token) headers['Authorization'] = 'Bearer ' + S.token;
  if (opts.json !== undefined) { headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.json); }
  let res;
  try { res = await fetch(API + path, { ...opts, headers }); }
  catch { throw new Error('Cannot reach the server.'); }
  if (res.status === 401 && !opts._retried && !path.startsWith('/api/auth/')) {
    if (await tryRefresh()) return api(path, { ...opts, _retried: true });
    location.href = 'index.html'; throw new Error('Session expired.');
  }
  if (res.status === 204) return null;
  let data = null; try { data = await res.json(); } catch {}
  if (!res.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === 'string' ? d : 'Request failed (' + res.status + ')');
  }
  return data;
}

/* ---------------- formatting ---------------- */
const fmtKm = m => (m / 1000 >= 100 ? (m / 1000).toFixed(0) : (m / 1000).toFixed(1)) + ' km';
const fmtDur = s => {
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
};

/* ---------------- map ---------------- */
function initMap() {
  map = L.map('map', { zoomControl: false }).setView([30.4, 70.5], 6);
  L.control.zoom({ position: 'bottomright' }).addTo(map);
  const dark = L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png',
    { maxZoom: 19, subdomains: 'abcd', attribution: '&copy; OpenStreetMap &copy; CARTO' }).addTo(map);
  const street = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    { maxZoom: 19, attribution: '&copy; OpenStreetMap' });
  const light = L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png',
    { maxZoom: 19, subdomains: 'abcd', attribution: '&copy; OpenStreetMap &copy; CARTO' });
  const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    { maxZoom: 19, attribution: 'Tiles &copy; Esri' });
  L.control.layers({ 'Dark': dark, 'Street': street, 'Report': light, 'Satellite': sat }, {},
    { position: 'topright', collapsed: true }).addTo(map);
  routeLayer = L.layerGroup().addTo(map);
  pinLayer = L.layerGroup().addTo(map);
  // click the map to drop a custom stop
  map.on('click', e => addWaypoint({ name: `Point ${S.wps.length + 1}`, lat: e.latlng.lat, lon: e.latlng.lng, custom: true }));
}

function drawPins() {
  pinLayer.clearLayers();
  S.wps.forEach((w, i) => {
    const isStart = i === 0, isEnd = i === S.wps.length - 1 && S.wps.length > 1;
    const bg = isStart ? '#0f9d58' : isEnd ? '#e5372a' : '#12324b';
    const m = L.marker([w.lat, w.lon], {
      draggable: true, zIndexOffset: 2000,
      icon: L.divIcon({ className: '', iconSize: [30, 30], iconAnchor: [15, 15],
        html: `<div class="rp-pin" style="--pin:${bg}">${i + 1}</div>` }),
    });
    m.bindTooltip(`${i + 1}. ${esc(w.name)}`, { direction: 'top', offset: [0, -14] });
    m.on('dragend', e => {
      const ll = e.target.getLatLng();
      w.lat = ll.lat; w.lon = ll.lng;
      if (!/\(moved\)$/.test(w.name)) w.name += ' (moved)';
      renderStops(); getRoute();          // re-route on drag, like Google
    });
    m.addTo(pinLayer);
  });
}

function drawRoutes() {
  routeLayer.clearLayers();
  if (!S.routes.length) { $('rpLegend').hidden = true; return; }
  $('rpLegend').hidden = S.routes.length < 2;

  // draw alternatives first (underneath), selected route on top
  S.routes.forEach((rt, i) => {
    if (i === S.picked) return;
    const alt = L.polyline(rt.geometry, { color: '#8b91c0', weight: 5, opacity: .5 }).addTo(routeLayer);
    alt.on('click', () => { S.picked = i; renderResults(); drawRoutes(); });
    alt.bindTooltip(`Alternative: ${fmtKm(rt.distance_m)} · ${fmtDur(rt.duration_s)}`, { sticky: true });
  });
  const best = S.routes[S.picked];
  if (best) {
    const dash = best.__straight ? '8 6' : null;
    // NEXQORA indigo, with a soft violet glow underneath
    L.polyline(best.geometry, { color: '#a855f7', weight: 11, opacity: .22 }).addTo(routeLayer);
    L.polyline(best.geometry, { color: '#6366f1', weight: 5, opacity: 1, dashArray: dash }).addTo(routeLayer);
    if (best.geometry.length) map.fitBounds(L.latLngBounds(best.geometry).pad(0.15));
  }
}

/* ---------------- stops ---------------- */
function addWaypoint(w) {
  if (S.wps.length >= 25) return toast('Maximum 25 stops.', true);
  S.wps.push(w);
  renderStops();
  if (S.wps.length >= 2) getRoute();
  else drawPins();
}

function renderStops() {
  $('rpCount').textContent = S.wps.length;
  $('rpWaypoints').innerHTML = S.wps.length
    ? S.wps.map((w, i) => `
      <div class="rp-wp">
        <span class="rp-seq">${i + 1}</span>
        <span class="rp-nm" title="${esc(w.name)}">${esc(w.name)}</span>
        <span class="rp-mv">
          <button class="mini" data-up="${i}" ${i === 0 ? 'disabled' : ''} title="Move up">↑</button>
          <button class="mini" data-del="${i}" title="Remove">✕</button>
        </span>
      </div>`).join('')
    : '<div class="empty" style="padding:14px">Add 2+ stops — search above, or click the map.</div>';
  drawPins();
}

/* ---------------- routing ---------------- */
function setStatus(html, cls = '') { $('rpStatus').className = 'rp-status ' + cls; $('rpStatus').innerHTML = html; }

async function getRoute() {
  if (S.wps.length < 2) { S.routes = []; drawRoutes(); renderResults(); return; }
  setStatus('<span class="spin-sm"></span> Calculating road route…', 'busy');
  try {
    const d = await api('/api/routing/route', {
      method: 'POST',
      json: { waypoints: S.wps.map(w => ({ lat: w.lat, lon: w.lon })), alternatives: true },
    });
    S.routes = d.routes.map(r => ({ ...r, __straight: !d.is_road_route }));
    S.picked = 0;
    $('enginePill').textContent = d.is_road_route ? 'REAL ROADS · OSRM' : 'STRAIGHT-LINE (fallback)';
    $('enginePill').className = 'rp-engine ' + (d.is_road_route ? 'live' : 'sim');
    setStatus(d.is_road_route
      ? (S.routes.length > 1
          ? `Found <b>${S.routes.length}</b> ways — click a grey route on the map to choose it.`
          : 'Shortest road route shown. No distinct alternative exists for these stops.')
      : `⚠ ${esc(d.note)}`, d.is_road_route ? 'ok' : 'warn');
    drawRoutes(); renderResults();
  } catch (e) {
    setStatus('⚠ ' + esc(e.message), 'warn');
  }
}

async function optimise() {
  if (S.wps.length < 3) return toast('Add at least 3 stops to optimise.', true);
  setStatus('<span class="spin-sm"></span> Finding the shortest order over real roads…', 'busy');
  try {
    const d = await api('/api/routing/optimise', {
      method: 'POST', json: { waypoints: S.wps.map(w => ({ lat: w.lat, lon: w.lon })) },
    });
    S.wps = d.order.map(i => S.wps[i]);
    renderStops();
    toast(d.is_road_route ? 'Stops reordered for the shortest road trip.'
                          : 'Routing engine offline — reordered using straight-line estimate.', !d.is_road_route);
    await getRoute();
  } catch (e) { setStatus('⚠ ' + esc(e.message), 'warn'); }
}

function renderResults() {
  if (!S.routes.length) { $('rpResults').innerHTML = ''; return; }
  const r = S.routes[S.picked];
  const legRows = r.legs.map((l, i) => `
    <div class="rp-leg">
      <span>${i + 1} → ${i + 2}</span>
      <span class="rp-leg-nm">${esc(S.wps[i]?.name || '')} → ${esc(S.wps[i + 1]?.name || '')}</span>
      <b>${fmtKm(l.distance_m)}</b><em>${fmtDur(l.duration_s)}</em>
    </div>`).join('');

  const ways = S.routes.length > 1 ? `
    <div class="sec">Ways <span class="pill">${S.routes.length}</span></div>
    <div class="rp-ways">
      ${S.routes.map((rt, i) => `
        <button class="rp-way ${i === S.picked ? 'on' : ''}" data-way="${i}">
          <b>${fmtDur(rt.duration_s)}</b>
          <span>${fmtKm(rt.distance_m)}${i === 0 ? ' · fastest' : ''}</span>
        </button>`).join('')}
    </div>` : '';

  $('rpResults').innerHTML = `
    <div class="sec">Route</div>
    <div class="rp-summary">
      <div><span>Distance</span><b>${fmtKm(r.distance_m)}</b></div>
      <div><span>Drive time</span><b>${fmtDur(r.duration_s)}</b></div>
      <div><span>Stops</span><b>${S.wps.length}</b></div>
    </div>
    ${ways}
    <div class="sec">Legs</div>
    <div class="rp-legs">${legRows}</div>`;

  $('rpResults').querySelectorAll('[data-way]').forEach(b =>
    b.onclick = () => { S.picked = +b.dataset.way; renderResults(); drawRoutes(); });
}

/* ---------------- wiring ---------------- */
function addByName(name) {
  const q = name.trim().toLowerCase();
  if (!q) return;
  const s = S.sites.find(x => x.name.toLowerCase() === q) || S.sites.find(x => x.name.toLowerCase().includes(q));
  if (!s) return toast('No site matches that name.', true);
  if (S.wps.some(w => w.id === s.id)) return toast('That stop is already in the route.', true);
  addWaypoint({ id: s.id, name: s.name, lat: s.lat, lon: s.lon, kind: s.kind });
}

async function boot() {
  if (!S.token) { location.href = 'index.html'; return; }
  initMap();
  try {
    const [sites, cfg] = await Promise.all([api('/api/sites/map'), api('/api/routing/config')]);
    S.sites = sites;
    $('rpSiteList').innerHTML = sites.slice(0, 2000).map(s => `<option value="${esc(s.name)}">`).join('');
    $('enginePill').textContent = cfg.default === 'osrm' ? 'REAL ROADS · OSRM' : cfg.default.toUpperCase();
    $('enginePill').className = 'rp-engine live';
  } catch (e) { toast(esc(e.message), true); }

  // preselect stops passed from the main app (?sites=1,2,3)
  const pre = new URLSearchParams(location.search).get('sites');
  if (pre) {
    pre.split(',').map(Number).forEach(id => {
      const s = S.sites.find(x => x.id === id);
      if (s && !S.wps.some(w => w.id === id)) S.wps.push({ id: s.id, name: s.name, lat: s.lat, lon: s.lon, kind: s.kind });
    });
  }
  renderStops();
  if (S.wps.length >= 2) getRoute();

  $('rpAdd').onchange = e => { addByName(e.target.value); e.target.value = ''; };
  $('rpGo').onclick = getRoute;
  $('rpOptimise').onclick = optimise;
  $('rpClear').onclick = () => { S.wps = []; S.routes = []; renderStops(); drawRoutes(); renderResults(); setStatus(''); };
  $('rpWaypoints').onclick = e => {
    const del = e.target.dataset.del, up = e.target.dataset.up;
    if (del != null) { S.wps.splice(+del, 1); renderStops(); getRoute(); }
    else if (up != null && +up > 0) {
      const i = +up; [S.wps[i - 1], S.wps[i]] = [S.wps[i], S.wps[i - 1]];
      renderStops(); getRoute();
    }
  };
}

boot();
