/* ==========================================================================
   Gas & Oil Pakistan — Retail Network Intelligence (frontend)
   Vanilla JS, no build step. Talks to the FastAPI backend.
   ========================================================================== */
'use strict';

const API = '';   // same-origin — the backend serves this page   // same-origin when served by FastAPI

const $ = id => document.getElementById(id);
const esc = s => (s == null ? '' : String(s)).replace(/[&<>"']/g,
  m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

// nf / fmtL / fmtPct live in format.js (loaded first) — one shared formatter.
// Fuel quantities are ALWAYS full Litres with separators (e.g. 37,990,000 L).
const ago = ts => {
  if (!ts) return 'never';
  const s = Math.floor((Date.now() - new Date(ts).getTime()) / 1000);
  if (s < 0) return 'just now';
  if (s < 60) return s + 's ago';
  if (s < 3600) return Math.floor(s / 60) + 'm ago';
  if (s < 86400) return Math.floor(s / 3600) + 'h ago';
  return Math.floor(s / 86400) + 'd ago';
};

/* ---------------- state ---------------- */
const S = {
  token: localStorage.getItem('gop.token') || null,
  user: null,
  sites: [],
  products: [],
  regionFilter: '',
  fuelFilter: null,
  markers: new Map(),
  drawerSite: null,
  tab: 'overview',
  poll: null,
};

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

/* ---------------- API client ---------------- */
async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (S.token) headers['Authorization'] = 'Bearer ' + S.token;
  if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.json);
  }

  let res;
  try {
    res = await fetch(API + path, { ...opts, headers });
  } catch {
    throw new Error('Cannot reach the server. Check your connection.');
  }

  // access token expired → try a one-shot refresh, then replay the request
  if (res.status === 401 && !opts._retried && !path.startsWith('/api/auth/')) {
    if (await tryRefresh()) return api(path, { ...opts, _retried: true });
    logout();
    throw new Error('Session expired — please sign in again.');
  }
  if (res.status === 401) { logout(); throw new Error('Session expired — please sign in again.'); }
  if (res.status === 204) return null;

  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }

  if (!res.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === 'string' ? d
      : Array.isArray(d) ? (d[0]?.msg || 'Validation failed')
      : 'Request failed (' + res.status + ')');
  }
  return data;
}

/* ---------------- auth ---------------- */
// Refresh the short-lived access token using the httponly refresh cookie.
// Deduped so concurrent 401s trigger a single refresh.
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
  const ok = await refreshing;
  refreshing = null;
  return ok;
}

$('loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  const btn = $('loginBtn'), err = $('loginErr');
  err.classList.add('hidden');
  btn.disabled = true; btn.textContent = 'Signing in…';
  try {
    const body = new URLSearchParams({ username: $('email').value.trim(), password: $('pw').value });
    const res = await fetch(API + '/api/auth/login', { method: 'POST', body });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Sign-in failed');
    S.token = data.access_token;
    localStorage.setItem('gop.token', S.token);
    await boot();
  } catch (ex) {
    err.textContent = ex.message;
    err.classList.remove('hidden');
  } finally {
    btn.disabled = false; btn.textContent = 'Sign in';
  }
});

function logout() {
  // best-effort server-side session revoke (sends the httponly refresh cookie)
  try { fetch(API + '/api/auth/logout', { method: 'POST' }); } catch (_) {}
  S.token = null;
  localStorage.removeItem('gop.token');
  clearInterval(S.poll);
  $('app').classList.add('hidden');
  $('boot').classList.add('hidden');
  $('login').classList.remove('hidden');
}
$('logout').onclick = logout;

/* ---------------- map ---------------- */
let map, cluster, depotLayer;

function initMap() {
  if (map) return;
  map = L.map('map', { zoomControl: false, preferCanvas: true }).setView([30.4, 70.5], 6);
  L.control.zoom({ position: 'bottomright' }).addTo(map);

  // Light basemap by default to match the GO light theme.
  const light = L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png',
    { maxZoom: 19, subdomains: 'abcd', attribution: '&copy; OpenStreetMap &copy; CARTO' }).addTo(map);
  const street = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    { maxZoom: 19, attribution: '&copy; OpenStreetMap' });
  const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    { maxZoom: 19, attribution: 'Tiles &copy; Esri' });
  const dark = L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png',
    { maxZoom: 19, subdomains: 'abcd', attribution: '&copy; OpenStreetMap &copy; CARTO' });

  L.control.layers({ 'Report': light, 'Street': street, 'Satellite': sat, 'Dark': dark }, {},
    { position: 'topright', collapsed: true }).addTo(map);

  cluster = L.markerClusterGroup({
    showCoverageOnHover: false, maxClusterRadius: 55, chunkedLoading: true, // perf: 1000s of pins
  }).addTo(map);
  depotLayer = L.layerGroup().addTo(map);

  map.on('zoomend', () => $('map').classList.toggle('labels', map.getZoom() >= 13));
}

/* ---------------- brand assets ----------------
   Real logos/photos live in assets/brands/ (see the README there). Each is
   optional: we probe once at boot and fall back to the initials badge / generic
   illustration if a file isn't present, so the map never breaks. Probing beats
   an inline onerror handler, which the CSP forbids. */
const BRAND_ASSETS = {
  go: 'assets/brands/go.png',
  aramco: 'assets/brands/aramco.png',
  depot: 'assets/brands/depot.jpg',
};
const brandReady = { go: false, aramco: false, depot: false };

const probeImage = url => new Promise(res => {
  const i = new Image();
  i.onload = () => res(true);
  i.onerror = () => res(false);
  i.src = url;
});

async function loadBrandAssets() {
  await Promise.all(Object.entries(BRAND_ASSETS).map(async ([k, url]) => {
    brandReady[k] = await probeImage(url);
  }));
}

// The default depot photo, else the bundled generic illustration.
const depotFallbackImage = () => (brandReady.depot ? BRAND_ASSETS.depot : DEPOT_PLACEHOLDER);

// Brand key shown on the map. Uses the same cached logo URLs as the pins;
// falls back to the text badges when a logo file is absent.
function renderMapLegend() {
  const el = $('mapLegend');
  if (!el) return;
  const item = (img, badgeHtml, label) =>
    `<span class="ml-item">${img ? `<img src="${img}" alt="">` : badgeHtml}<i>${label}</i></span>`;
  el.innerHTML =
    item(brandReady.go ? BRAND_ASSETS.go : null, '<b class="ml-badge">GO</b>', 'GO station') +
    item(brandReady.aramco ? BRAND_ASSETS.aramco : null, '<b class="ml-badge">AR</b>', 'Aramco') +
    item(brandReady.depot ? BRAND_ASSETS.depot : null, '<b class="ml-badge">🛢</b>', 'Depot');
}

function brandOf(s) {
  const t = (s.roType || '').toLowerCase();
  if (t.includes('aramco')) return { cls: 'aramco', txt: 'AR', logo: brandReady.aramco ? BRAND_ASSETS.aramco : null };
  if (t.includes('coco')) return { cls: 'coco', txt: 'CO', logo: brandReady.go ? BRAND_ASSETS.go : null };
  return { cls: '', txt: 'GO', logo: brandReady.go ? BRAND_ASSETS.go : null };   // GO dealer network
}

const regionColors = {};
function colorFor(region) {
  if (!regionColors[region]) {
    const keys = Object.keys(regionColors).length;
    regionColors[region] = `hsl(${(keys * 47) % 360},68%,48%)`;
  }
  return regionColors[region];
}

function drawSites() {
  cluster.clearLayers();
  depotLayer.clearLayers();
  S.markers.clear();

  const stations = [], depots = [];
  for (const s of S.sites) {
    if (S.regionFilter && s.region !== S.regionFilter) continue;
    (s.kind === 'depot' ? depots : stations).push(s);
  }

  const batch = [];
  for (const s of stations) {
    const b = brandOf(s);
    const flagged = s.coordsFlagged ? ' coords-flagged' : '';
    const m = L.marker([s.lat, s.lon], {
      icon: L.divIcon({
        className: '',
        html: `<div class="stn ${b.cls} ${b.logo ? 'has-logo' : ''}${flagged}" style="--c:${colorFor(s.region)}">
                 <div class="bd">${b.logo ? `<img src="${b.logo}" alt="">` : b.txt}</div>
                 <div class="lb">${esc(s.name)}</div></div>`,
        iconSize: [26, 26], iconAnchor: [13, 13],
      }),
    });
    m.bindTooltip(esc(s.name) + (s.coordsFlagged ? ' — ⚠ coordinates need verification' : ''),
      { direction: 'top', offset: [0, -14] });
    m.on('click', () => openSite(s.id));
    S.markers.set(s.id, m);
    batch.push(m);
  }
  cluster.addLayers(batch);   // bulk add = far faster than one-by-one

  for (const d of depots) {
    // a depot pin shows its OWN uploaded photo when it has one, else the default
    // terminal photo, else the generic illustration — never a bare icon
    const img = d.image || depotFallbackImage();
    const m = L.marker([d.lat, d.lon], {
      zIndexOffset: 1200,
      icon: L.divIcon({
        className: '',
        html: `<div class="dpt"><div class="bd"><img src="${esc(img)}" alt=""></div>
                 <div class="lb">${esc(d.name)}</div></div>`,
        iconSize: [34, 34], iconAnchor: [17, 17],
      }),
    });
    m.bindTooltip(
      `<div class="depot-tip"><img src="${esc(d.image || depotFallbackImage())}" alt="">
         <div><b>${esc(d.name)}</b><span>Depot / terminal</span></div></div>`,
      { direction: 'top', offset: [0, -16], className: 'depot-tip-wrap', sticky: false });
    m.on('click', () => openSite(d.id));
    S.markers.set(d.id, m);
    depotLayer.addLayer(m);
  }

  const pts = [...stations, ...depots].map(s => [s.lat, s.lon]);
  if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.1));

  $('siteList').innerHTML = stations.slice(0, 1500)
    .map(s => `<option value="${esc(s.name)}">`).join('');
}

/* ---------------- rail: KPIs, fuels, alerts ---------------- */
async function loadOverview() {
  try {
    const o = await api('/api/analytics/overview');
    $('kpis').innerHTML = [
      ['b', nf.format(o.stations), 'Outlets'],
      ['', nf.format(o.depots), 'Depots'],
      ['', nf.format(o.regions), 'Regions'],
      ['', nf.format(o.zones), 'Zones'],
      ['', nf.format(o.tanks), 'Tanks'],
      ['g', nf.format(o.products), 'Products'],
    ].map(([c, v, l]) => `<div class="kpi ${c}"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');

    $('utilTxt').innerHTML = `<b>${fmtL(o.stock)}</b> of ${fmtL(o.capacity)} · ${o.utilisation.toFixed(1)}%`;
    $('utilBar').style.width = Math.min(100, o.utilisation) + '%';
  } catch (e) { console.error(e); }
}

async function loadFuels() {
  try {
    const list = await api('/api/analytics/by-product');
    S.products = await api('/api/products');
    $('fuels').innerHTML = list.map(p => `
      <div class="fuel ${S.fuelFilter === p.id ? 'on' : ''}" style="--pc:${esc(p.color)}" data-p="${p.id}">
        <div class="n"><i></i>${esc(p.name)}</div>
        <div class="v">${fmtL(p.stock)}</div>
        <div class="s">${p.tanks} tanks · ${p.utilisation.toFixed(0)}% full</div>
        <div class="s">${fmtL(p.remaining)} free</div>
        <div class="s">Rs ${p.price}/L</div>
      </div>`).join('') || '<div class="empty">No active products</div>';

    $('fuels').querySelectorAll('[data-p]').forEach(el => el.onclick = () => {
      const id = +el.dataset.p;
      S.fuelFilter = S.fuelFilter === id ? null : id;
      loadFuels();
      loadSites();
      toast(S.fuelFilter
        ? `Map filtered to sites stocking <b>${esc(list.find(x => x.id === id).name)}</b>.`
        : 'Fuel filter cleared.');
    });
  } catch (e) { console.error(e); }
}

async function loadAlerts() {
  try {
    const a = await api('/api/analytics/alerts?limit=25');
    $('alertCount').textContent = a.length;
    $('alerts').innerHTML = a.length ? a.map(x => `
      <div class="alert" data-s="${x.site_id}">
        <span class="lv">${x.level.toFixed(0)}%</span>
        <div class="tx"><b>${esc(x.site)}</b><span>${esc(x.tank)} · ${esc(x.product || '—')} · ${fmtL(x.volume)}</span></div>
      </div>`).join('')
      : '<div class="empty" style="padding:16px">No tanks below critical level.</div>';

    $('alerts').querySelectorAll('[data-s]').forEach(el =>
      el.onclick = () => openSite(+el.dataset.s));
  } catch (e) { console.error(e); }
}

async function loadSites() {
  const qs = S.fuelFilter ? `?product_id=${S.fuelFilter}` : '';
  S.sites = await api('/api/sites/map' + qs);
  drawSites();
}

async function loadFilters() {
  const f = await api('/api/sites/filters');
  $('regionSel').innerHTML = '<option value="">All regions</option>' +
    f.regions.map(r => `<option>${esc(r)}</option>`).join('');
}

async function loadAtgStatus() {
  try {
    const s = await api('/api/atg/status');
    const pill = $('atgPill');
    const sim = s.mode === 'SIMULATED';
    pill.className = 'atg-pill ' + (sim ? 'sim' : 'live');
    pill.innerHTML = `<span class="dot-pulse"></span><span class="txt">${sim ? 'ATG SIMULATED' : 'ATG LIVE'} · ${ago(s.last_sync)}</span>`;
    pill.title = sim
      ? 'The ATG simulator is running — tank readings are synthetic, not real gauge data. Set ATG_SIMULATOR=false and feed /api/atg/ingest for live data.'
      : 'Receiving live gauge readings.';
  } catch (e) { console.error(e); }
}

/* ---------------- drawer ---------------- */
const TABS = [['overview', 'Overview'], ['tanks', 'Tanks & ATG'],
              ['products', 'Products'], ['ledger', 'Inventory'], ['audit', 'Audit']];

// Depots get an extra Manual ATG tab (no automatic gauging).
function tabsFor(site) {
  if (site.kind !== 'depot') return TABS;
  return [['overview', 'Overview'], ['tanks', 'Tanks & ATG'], ['manual', 'Manual ATG'],
          ['products', 'Products'], ['ledger', 'Inventory'], ['audit', 'Audit']];
}

async function openSite(id) {
  S.drawerSite = id;
  S.tab = 'overview';
  $('drawer').classList.add('open');
  $('dwBody').innerHTML = '<div style="display:grid;place-items:center;padding:40px"><div class="spin"></div></div>';
  await paintDrawer();
  clearInterval(S.poll);
  S.poll = setInterval(() => {
    if ($('drawer').classList.contains('open') && ['overview', 'tanks'].includes(S.tab)) paintDrawer(true);
  }, 30000);   // 30s — gauge data only changes every few minutes now
}
function closeDrawer() {
  $('drawer').classList.remove('open');
  // send the window back to its docked position so it slides out cleanly
  if (window.Dialog && Dialog.resetDrag) Dialog.resetDrag($('drawer'));
  S.drawerSite = null;
  clearInterval(S.poll);
}
$('dwX').onclick = closeDrawer;

/* The site panel behaves like a window: drag it by its header, and clicking
   anywhere outside it dismisses it. Guarded so a stale/cached dialog.js can
   never abort the rest of this file. */
if (window.Dialog && Dialog.makeDraggable) Dialog.makeDraggable($('drawer'), $('dwH'));

document.addEventListener('mousedown', e => {
  if (!$('drawer').classList.contains('open')) return;
  // ignore clicks on the panel itself, on a dialog, or on anything that OPENS
  // the panel (map markers, alert rows) — otherwise it would close instantly
  if (e.target.closest(
    '#drawer, #modal, #toast, .leaflet-marker-icon, .leaflet-popup, .leaflet-control, #alerts, .route-fab'
  )) return;
  closeDrawer();
});

const canWrite = () => S.user && ['admin', 'manager'].includes(S.user.role);
const isAdmin = () => S.user && S.user.role === 'admin';

function gauge(pct, color) {
  const R = 27, C = 2 * Math.PI * R;
  const off = C * (1 - Math.max(0, Math.min(100, pct)) / 100);
  return `<div class="gauge"><svg width="66" height="66" viewBox="0 0 66 66">
    <circle cx="33" cy="33" r="${R}" fill="none" stroke="#e4e9ee" stroke-width="7"/>
    <circle cx="33" cy="33" r="${R}" fill="none" stroke="${color}" stroke-width="7"
      stroke-linecap="round" stroke-dasharray="${C.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"
      style="transition:stroke-dashoffset .8s cubic-bezier(.4,0,.2,1)"/>
  </svg><div class="g-v">${Math.round(pct)}%</div></div>`;
}
const STC = { normal: 'var(--ok)', low: 'var(--low)', critical: 'var(--crit)',
              overflow: 'var(--over)', refilling: 'var(--fill)' };

async function paintDrawer(silent) {
  if (!S.drawerSite) return;
  let d;
  try {
    d = await api(`/api/sites/${S.drawerSite}/dashboard`);
  } catch (e) {
    if (!silent) $('dwBody').innerHTML = `<div class="empty">${esc(e.message)}</div>`;
    return;
  }
  const site = d.site, isDepot = site.kind === 'depot';

  $('dwH').classList.toggle('depot', isDepot);
  renderDepotImage(site, isDepot);
  $('dwTitle').textContent = site.name;
  $('dwSub').textContent = isDepot
    ? `Depot / terminal · ${site.lat.toFixed(4)}, ${site.lon.toFixed(4)}`
    : [site.region, site.zone, site.ro_type].filter(Boolean).join(' · ');

  const tabs = tabsFor(site);
  if (!tabs.some(([k]) => k === S.tab)) S.tab = 'overview';
  $('dwTabs').innerHTML = tabs.map(([k, l]) =>
    `<button class="${k === S.tab ? 'on' : ''}" data-t="${k}">${l}</button>`).join('');
  $('dwTabs').querySelectorAll('[data-t]').forEach(b =>
    b.onclick = () => { S.tab = b.dataset.t; paintDrawer(); });

  const P = { overview: paneOverview, tanks: paneTanks, products: paneProducts,
              ledger: paneLedger, audit: paneAudit,
              manual: dd => window.ManualATG.pane(dd) };
  try {
    $('dwBody').innerHTML = await (P[S.tab] || paneOverview)(d);
    bindPane(d);
  } catch (e) {
    console.error(e);
    $('dwBody').innerHTML = `<div class="empty">Could not load this view.<br><small>${esc(e.message)}</small></div>`;
  }
}

/* ---------------- depot image (branding) ---------------- */
const DEPOT_PLACEHOLDER = 'assets/depot-placeholder.svg';

function renderDepotImage(site, isDepot) {
  const wrap = $('dwImg');
  if (!isDepot) { wrap.hidden = true; return; }
  wrap.hidden = false;
  const has = !!site.image;
  $('dwImgEl').src = has ? site.image : depotFallbackImage();
  wrap.classList.toggle('placeholder', !has);
  $('dwImgActions').hidden = !canWrite();
  $('dwImgRemove').hidden = !has;
  if (canWrite()) {
    $('dwImgUpload').onclick = () => $('dwImgFile').click();
    $('dwImgFile').onchange = e => { uploadDepotImage(site.id, e.target.files[0]); e.target.value = ''; };
    $('dwImgRemove').onclick = () => removeDepotImage(site.id);
  }
}

async function uploadDepotImage(id, file) {
  if (!file) return;
  const fd = new FormData();
  fd.append('file', file);
  try {
    const res = await fetch(API + `/api/sites/${id}/image`, {
      method: 'POST', headers: { Authorization: 'Bearer ' + S.token }, body: fd,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || 'Upload failed');
    toast('Depot image updated.');
    await paintDrawer(); loadSites();
  } catch (e) { toast(esc(e.message), true); }
}

async function removeDepotImage(id) {
  if (!confirm('Remove the depot image and show the placeholder again?')) return;
  try {
    await api(`/api/sites/${id}/image`, { method: 'DELETE' });
    toast('Depot image removed.');
    await paintDrawer(); loadSites();
  } catch (e) { toast(esc(e.message), true); }
}

function paneOverview(d) {
  const s = d.summary, site = d.site, isDepot = site.kind === 'depot';
  const k = (c, v, l) => `<div class="kpi ${c}"><div class="v">${v}</div><div class="l">${l}</div></div>`;
  return `
    <div class="kpis" style="grid-template-columns:repeat(3,1fr)">
      ${k('b', fmtL(s.capacity), 'Capacity')}
      ${k('g', fmtL(s.stock), 'Current stock')}
      ${k('', fmtL(s.remaining), 'Remaining')}
      ${k('', s.utilisation.toFixed(1) + '<small>%</small>', 'Utilisation')}
      ${k('', s.tanks, 'Tanks')}
      ${k(s.alerts ? 'r' : 'g', s.alerts, 'Alerts')}
      ${isDepot ? k('', nf.format(s.connected_outlets), 'Connected outlets') : ''}
      ${isDepot ? k('', fmtL(s.receipts), 'Total inflow') : ''}
      ${isDepot ? k('', fmtL(s.sales), 'Total outflow') : ''}
    </div>

    <div class="sec">Product availability</div>
    <div class="fuels">
      ${d.products.length ? d.products.map(p => `
        <div class="fuel" style="--pc:${esc(p.color)}">
          <div class="n"><i></i>${esc(p.name)}</div>
          <div class="v">${fmtL(p.stock)}</div>
          <div class="s">${p.tanks} tank(s)</div>
          <div class="s">${p.capacity ? (p.stock / p.capacity * 100).toFixed(0) : 0}% full</div>
        </div>`).join('') : '<div class="empty">No products assigned to this site.</div>'}
    </div>

    <div class="sec">Site information</div>
    <table class="tbl">
      ${[['Depot', site.depot ? site.depot.name : (isDepot ? 'This is a depot' : '—')],
         ['Sales Region', site.region || '—'],
         ['Sales Zone', site.zone || '—'],
         ['Retail Outlet', isDepot ? 'Depot / Terminal' : (site.ro_type || '—')],
         ['BP No.', site.bp_no || '—'],
         ['Contact', site.phone || '—'],
         ['Address', site.address || '—'],
         ['Coordinates', site.lat.toFixed(5) + ', ' + site.lon.toFixed(5)]]
        .map(([a, b]) => `<tr><td style="color:var(--muted);width:110px">${a}</td><td><b>${esc(b)}</b></td></tr>`).join('')}
    </table>`;
}

function paneTanks(d) {
  if (!d.tanks.length) return '<div class="empty">No tanks configured at this site.</div>';
  return `<div class="sec">Tank gauging
      ${canWrite() ? '<button class="link" id="addTank">+ Add tank</button>' : ''}
    </div>` +
    d.tanks.map(t => {
      const r = t.reading, p = t.product, col = STC[r.status] || '#888';
      return `<div class="tank">
        ${gauge(r.level_pct, col)}
        <div class="tk">
          <div class="tk-h">
            <b>${esc(t.name)}</b>
            <span class="chip"><i style="background:${p ? esc(p.color) : '#888'}"></i>${p ? esc(p.name) : 'Unassigned'}</span>
            <span class="st ${r.status}">${r.status}</span>
          </div>
          <div class="meta">
            <span>Tank #<b>${t.tank_no}</b></span>
            <span>Capacity <b>${fmtL(t.capacity)}</b></span>
            <span>Stock <b>${fmtL(r.volume)}</b></span>
            <span>Ullage <b>${fmtL(r.ullage)}</b></span>
          </div>
          <div class="bar">
            <i style="width:${Math.min(100, r.level_pct)}%;background:${col}"></i>
            <span class="m" style="left:${t.critical_pct}%" title="Critical ${t.critical_pct}%"></span>
            <span class="m" style="left:${t.safe_pct}%" title="Safe ${t.safe_pct}%"></span>
          </div>
          <div class="meta" style="margin-top:6px">
            <span>Safe <b>${fmtL(r.safe_litres)}</b></span>
            <span>Critical <b>${fmtL(r.critical_litres)}</b></span>
            <span>Health <b style="color:${r.health < 70 ? 'var(--crit)' : 'var(--ok)'}">${r.health}%</b></span>
          </div>
          <div class="atg">
            <div>Level<b>${fmtPct(r.level_pct)}</b></div>
            <div>Volume<b>${fmtL(r.volume)}</b></div>
            <div>Water<b style="color:${r.water_mm > 18 ? 'var(--crit)' : 'inherit'}">${r.water_mm.toFixed(1)} mm</b></div>
            <div>Temp<b>${r.temperature_c.toFixed(1)}°C</b></div>
            <div>Density<b>${r.density.toFixed(3)}</b></div>
            <div>Ullage<b>${fmtL(r.ullage)}</b></div>
          </div>
          ${r.loss_alert ? `<div class="warnbox">⚠ <b>Integrity alert</b> — water ${r.water_mm.toFixed(1)}mm, health ${r.health}%. Possible water ingress or fuel loss. Inspect this tank.</div>` : ''}
          <div class="sync">
            <span>Synced ${ago(r.recorded_at)} · source <b>${esc(r.source)}</b></span>
            ${canWrite() ? `<button class="mini" data-reassign="${t.id}">Change product</button>` : ''}
          </div>
        </div></div>`;
    }).join('');
}

async function paneProducts() {
  const list = await api('/api/products');
  S.products = list;
  return `<div class="sec">Fuel products
      ${canWrite() ? '<button class="link" id="newProd">+ New product</button>' : ''}
    </div>
    ${list.map(p => `
      <div class="prow ${p.is_active ? '' : 'off'}">
        <span class="sw" style="background:${esc(p.color)}"></span>
        <div class="i">
          <b>${esc(p.name)}</b>
          <span>${esc(p.code)} · ${esc(p.category || '—')} · Rs ${p.price_per_unit}/${esc(p.unit)} · ${p.is_active ? 'Active' : 'Disabled'}</span>
        </div>
        ${canWrite() ? `
          <button class="mini" data-pe="${p.id}">Edit</button>
          <button class="mini" data-pt="${p.id}" data-a="${p.is_active}">${p.is_active ? 'Disable' : 'Enable'}</button>
          <button class="mini danger" data-pd="${p.id}">Delete</button>` : ''}
      </div>`).join('')}
    <div class="warnbox">Fuel products are fully dynamic — create as many as you need. A product can only be
    deleted when it has no transaction history and is not assigned to any tank; otherwise disable it.</div>`;
}

async function paneLedger(d) {
  const tx = await api(`/api/sites/${S.drawerSite}/transactions?limit=100`);
  const s = d.summary;
  const k = (c, v, l) => `<div class="kpi ${c}"><div class="v">${v}</div><div class="l">${l}</div></div>`;
  return `
    <div class="kpis" style="grid-template-columns:repeat(3,1fr)">
      ${k('g', fmtL(s.stock), 'Current stock')}
      ${k('', fmtL(s.capacity), 'Total capacity')}
      ${k('', fmtL(s.remaining), 'Remaining cap.')}
      ${k('', fmtL(s.sales), 'Recorded sales')}
      ${k('', fmtL(s.receipts), 'Receipts & refills')}
      ${k('r', fmtL(s.losses), 'Fuel losses')}
    </div>
    <div class="sec">Transactions
      ${canWrite() ? '<button class="link" id="newTx">+ Record transaction</button>' : ''}
    </div>
    ${tx.length ? `<table class="tbl">
      <thead><tr><th>When</th><th>Type</th><th>Product</th><th class="n">Litres</th><th>Note</th></tr></thead>
      <tbody>${tx.map(t => {
        const p = S.products.find(x => x.id === t.product_id);
        return `<tr><td>${ago(t.created_at)}</td><td><b>${esc(t.tx_type)}</b></td>
          <td>${p ? esc(p.name) : '—'}</td><td class="n">${fmtL(t.litres)}</td>
          <td>${esc(t.note || '')}</td></tr>`;
      }).join('')}</tbody></table>`
      : '<div class="empty">No transactions recorded at this site yet.</div>'}`;
}

async function paneAudit() {
  if (!canWrite()) return '<div class="empty">The audit trail requires manager access.</div>';
  const a = await api('/api/audit?limit=120');
  return `<div class="sec">Audit trail (${a.length})</div>
    ${a.length ? `<table class="tbl">
      <thead><tr><th>When</th><th>Action</th><th>By</th><th>Detail</th></tr></thead>
      <tbody>${a.map(e => `<tr><td>${ago(e.created_at)}</td><td><b>${esc(e.action)}</b></td>
        <td>${esc(e.actor)}</td>
        <td style="font-size:10px;color:var(--muted)">${esc((e.detail || '').slice(0, 110))}</td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">No audit entries yet.</div>'}`;
}

function bindPane(d) {
  const b = $('dwBody');
  b.querySelectorAll('[data-reassign]').forEach(el =>
    el.onclick = () => reassignModal(+el.dataset.reassign, d));
  b.querySelectorAll('[data-pe]').forEach(el =>
    el.onclick = () => productModal(S.products.find(p => p.id === +el.dataset.pe)));
  b.querySelectorAll('[data-pt]').forEach(el => el.onclick = async () => {
    try {
      await api(`/api/products/${el.dataset.pt}`, { method: 'PATCH', json: { is_active: el.dataset.a !== 'true' } });
      await paintDrawer(); loadFuels();
      toast('Product updated.');
    } catch (e) { toast(esc(e.message), true); }
  });
  b.querySelectorAll('[data-pd]').forEach(el => el.onclick = async () => {
    const id = +el.dataset.pd;
    try {
      const chk = await api(`/api/products/${id}/deletable`);
      if (!chk.ok) return toast('Cannot delete — ' + esc(chk.reason) + '. Disable it instead.', true);
      const p = S.products.find(x => x.id === id);
      if (!confirm(`Delete "${p.name}"? This cannot be undone.`)) return;
      await api(`/api/products/${id}`, { method: 'DELETE' });
      await paintDrawer(); loadFuels();
      toast('Product deleted.');
    } catch (e) { toast(esc(e.message), true); }
  });
  const np = $('newProd'); if (np) np.onclick = () => productModal(null);
  const nt = $('newTx'); if (nt) nt.onclick = () => txModal(d);
  const at = $('addTank'); if (at) at.onclick = () => tankModal(d);
  if (S.tab === 'manual' && window.ManualATG) window.ManualATG.bind(d);
}

/* ---------------- modals ----------------
   modal() and closeModal() are provided by dialog.js (the reusable dialog
   system): draggable, min/max, ESC/Enter, singleton, animated. The dialog
   markup ids (mTitle/mBody/mFoot/mSave) are unchanged, so these callers are
   untouched. */
function productModal(p) {
  const e = p || { name: '', code: '', category: '', color: '#0f9d58', price_per_unit: 0, unit: 'Litres' };
  modal(p ? 'Edit fuel product' : 'New fuel product', `
    <div class="fld"><label>Product name</label>
      <input id="fN" value="${esc(e.name)}" placeholder="e.g. Euro V Diesel"></div>
    <div class="f2">
      <div class="fld"><label>Code</label><input id="fC" value="${esc(e.code)}" placeholder="EVD"></div>
      <div class="fld"><label>Category</label><input id="fG" value="${esc(e.category)}" placeholder="Distillate"></div>
    </div>
    <div class="f2">
      <div class="fld"><label>Price / litre (Rs)</label>
        <input id="fP" type="number" step="0.01" min="0" value="${e.price_per_unit}"></div>
      <div class="fld"><label>Unit</label><input id="fU" value="${esc(e.unit || 'Litres')}"></div>
    </div>
    <div class="fld" style="margin-bottom:0"><label>Colour</label>
      <input id="fL" type="color" value="${esc(e.color)}"></div>`,
    `<button class="mini" data-close>Cancel</button>
     <button class="btn primary" id="mSave">${p ? 'Save changes' : 'Create product'}</button>`);

  $('mSave').onclick = async () => {
    const body = {
      name: $('fN').value.trim(), code: $('fC').value.trim().toUpperCase(),
      category: $('fG').value.trim(), price_per_unit: parseFloat($('fP').value) || 0,
      unit: $('fU').value.trim() || 'Litres', color: $('fL').value,
    };
    if (!body.name || !body.code) return toast('Name and code are required.', true);
    try {
      if (p) await api(`/api/products/${p.id}`, { method: 'PATCH', json: body });
      else await api('/api/products', { method: 'POST', json: body });
      closeModal(); await paintDrawer(); loadFuels(); loadOverview();
      toast(`Product <b>${esc(body.name)}</b> saved.`);
    } catch (ex) { toast(esc(ex.message), true); }
  };
}

function reassignModal(tankId, d) {
  const t = d.tanks.find(x => x.id === tankId);
  const r = t.reading;
  const empty = r.volume <= t.capacity * 0.005;
  const active = S.products.filter(p => p.is_active);

  modal('Reassign product — ' + t.name, `
    ${empty ? '' : `<div class="warnbox">This tank still holds <b>${fmtL(r.volume)}</b>.
      Policy requires a tank to be <b>empty</b> before its product changes — mixing products
      is a contamination risk. ${isAdmin()
        ? 'As an administrator you may override; the residual volume and the override are written to the audit log.'
        : 'Only an <b>administrator</b> can override this.'}</div>`}
    <div class="fld"><label>Assign product</label>
      <select id="rP">${active.map(p =>
        `<option value="${p.id}" ${t.product && p.id === t.product.id ? 'selected' : ''}>${esc(p.name)} (${esc(p.code)})</option>`).join('')}
      </select></div>
    ${(!empty && isAdmin()) ? `<label class="chk"><input type="checkbox" id="rO">
      I am an administrator — override the empty-tank requirement</label>` : ''}`,
    `<button class="mini" data-close>Cancel</button>
     <button class="btn primary" id="mSave" ${(!empty && !isAdmin()) ? 'disabled' : ''}>Reassign</button>`);

  $('mSave').onclick = async () => {
    try {
      const res = await api(`/api/tanks/${tankId}/reassign`, {
        method: 'POST',
        json: { product_id: +$('rP').value, admin_override: $('rO') ? $('rO').checked : false },
      });
      closeModal(); await paintDrawer(); loadFuels();
      toast(res.admin_override
        ? `Reassigned with <b>admin override</b> — ${fmtL(res.residual_litres)} residual logged to audit.`
        : 'Tank reassigned.');
    } catch (ex) { toast(esc(ex.message), true); }
  };
}

function txModal(d) {
  modal('Record inventory transaction', `
    <div class="fld"><label>Type</label><select id="xT">
      ${['RECEIPT', 'SALE', 'REFILL', 'TRANSFER', 'LOSS', 'ADJUSTMENT'].map(t => `<option>${t}</option>`).join('')}
    </select></div>
    <div class="fld"><label>Tank</label><select id="xK">
      ${d.tanks.map(t => `<option value="${t.id}">${esc(t.name)} — ${t.product ? esc(t.product.name) : 'Unassigned'}</option>`).join('')}
    </select></div>
    <div class="f2">
      <div class="fld"><label>Litres</label><input id="xL" type="number" min="1" step="1" value="1000"></div>
      <div class="fld"><label>Unit price (Rs)</label><input id="xP" type="number" min="0" step="0.01" value="0"></div>
    </div>
    <div class="fld" style="margin-bottom:0"><label>Note</label>
      <input id="xN" placeholder="e.g. Tanker TX-441"></div>`,
    `<button class="mini" data-close>Cancel</button>
     <button class="btn primary" id="mSave">Record</button>`);

  $('mSave').onclick = async () => {
    const litres = parseFloat($('xL').value);
    if (!litres || litres <= 0) return toast('Enter a litre amount greater than zero.', true);
    try {
      await api(`/api/sites/${S.drawerSite}/transactions`, {
        method: 'POST',
        json: { tank_id: +$('xK').value, tx_type: $('xT').value, litres,
                unit_price: parseFloat($('xP').value) || 0, note: $('xN').value.trim() },
      });
      closeModal(); S.tab = 'ledger'; await paintDrawer();
      toast('Transaction recorded.');
    } catch (ex) { toast(esc(ex.message), true); }
  };
}

function tankModal(d) {
  const active = S.products.filter(p => p.is_active);
  const nextNo = Math.max(0, ...d.tanks.map(t => t.tank_no)) + 1;
  modal('Add tank', `
    <div class="f2">
      <div class="fld"><label>Tank number</label><input id="tNo" type="number" min="1" value="${nextNo}"></div>
      <div class="fld"><label>Capacity (litres)</label><input id="tC" type="number" min="1" value="30000"></div>
    </div>
    <div class="fld"><label>Tank name</label><input id="tN" value="UG Tank ${nextNo}"></div>
    <div class="fld"><label>Product</label><select id="tP">
      ${active.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select></div>
    <div class="f2">
      <div class="fld"><label>Safe level %</label><input id="tS" type="number" min="1" max="100" value="35"></div>
      <div class="fld"><label>Critical level %</label><input id="tK" type="number" min="1" max="100" value="15"></div>
    </div>`,
    `<button class="mini" data-close>Cancel</button>
     <button class="btn primary" id="mSave">Create tank</button>`);

  $('mSave').onclick = async () => {
    try {
      await api(`/api/sites/${S.drawerSite}/tanks`, {
        method: 'POST',
        json: { tank_no: +$('tNo').value, name: $('tN').value.trim(), capacity: +$('tC').value,
                product_id: +$('tP').value, safe_pct: +$('tS').value, critical_pct: +$('tK').value },
      });
      closeModal(); S.tab = 'tanks'; await paintDrawer(); loadOverview(); loadFuels();
      toast('Tank created.');
    } catch (ex) { toast(esc(ex.message), true); }
  };
}

/* ---------------- rail interactions ---------------- */
$('regionSel').onchange = e => { S.regionFilter = e.target.value; drawSites(); };
$('searchBox').onchange = e => {
  const q = e.target.value.trim().toLowerCase();
  const s = S.sites.find(x => x.name.toLowerCase() === q) ||
            S.sites.find(x => x.name.toLowerCase().includes(q));
  if (!s) return toast('No outlet matches that name.', true);
  map.flyTo([s.lat, s.lon], 14, { duration: .8 });
  const m = S.markers.get(s.id);
  if (m && cluster.hasLayer(m)) cluster.zoomToShowLayer(m, () => openSite(s.id));
  else openSite(s.id);
};
$('burger').onclick = () => $('rail').classList.toggle('open');
$('mapwrap').addEventListener('click', () => {
  if (window.innerWidth <= 960) $('rail').classList.remove('open');
});

/* ---------------- boot ---------------- */
async function boot() {
  $('login').classList.add('hidden');
  $('boot').classList.remove('hidden');
  try {
    S.user = await api('/api/auth/me');
    $('userName').textContent = S.user.full_name || S.user.email;
    $('userRole').textContent = S.user.role;

    initMap();
    await loadBrandAssets();   // must resolve before the first drawSites()
    renderMapLegend();
    await Promise.all([loadFilters(), loadSites(), loadOverview(), loadFuels(), loadAlerts(), loadAtgStatus()]);
    // (route planning lives on its own page — see route.html / route_page.js)

    $('boot').classList.add('hidden');
    $('app').classList.remove('hidden');
    setTimeout(() => map.invalidateSize(), 100);

    // background refresh — cheap endpoints only, once a minute is plenty
    setInterval(() => { loadAtgStatus(); loadAlerts(); loadOverview(); loadFuels(); }, 60000);
  } catch (e) {
    console.error(e);
    $('boot').classList.add('hidden');
    if (S.token) { toast(esc(e.message), true); logout(); }
    else $('login').classList.remove('hidden');
  }
}

if (S.token) boot();
else { $('login').classList.remove('hidden'); $('boot').classList.add('hidden'); }
