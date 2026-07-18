/* ==========================================================================
   Manual ATG — depot-only tab.
   Depots have no automatic gauging, so stock is entered by hand and moves
   through draft -> submitted -> verified. The latest verified reading drives
   the depot dashboard (source = "manual"). Corrections never overwrite history.

   Self-contained module. Reuses app.js globals: api, esc, fmtL, nf, ago,
   toast, S, canWrite, paintDrawer, modal, closeModal.
   ========================================================================== */
'use strict';

(function () {
  const STATUS_COLOR = {
    draft: '#8a94a6', submitted: '#d97706', verified: '#2e9b4e', corrected: '#e11b22',
  };
  let chartTank = null;   // tank id currently shown in the trend chart

  const num = v => { const n = parseFloat(v); return isNaN(n) ? 0 : n; };
  const optNum = v => { const s = String(v ?? '').trim(); return s === '' ? null : parseFloat(s); };

  /* -------- hand-rolled SVG stock-trend chart (no chart lib) -------- */
  function trendChart(rows) {
    const pts = rows
      .filter(r => r.status !== 'draft')
      .map(r => ({ t: new Date(r.reading_at).getTime(), v: r.current_stock_l || 0, s: r.status }))
      .sort((a, b) => a.t - b.t);

    if (pts.length === 0)
      return '<div class="empty" style="padding:20px">No submitted/verified readings to chart yet.</div>';

    // left pad is wide enough for full Litres axis labels (e.g. "1,450,500 L")
    const W = 640, H = 200, pad = { l: 96, r: 16, t: 16, b: 26 };
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    const vs = pts.map(p => p.v);
    let min = Math.min(...vs), max = Math.max(...vs);
    if (min === max) { min = min * 0.98; max = max * 1.02 || 1; }
    const tMin = pts[0].t, tMax = pts[pts.length - 1].t || pts[0].t + 1;
    const x = t => pad.l + (tMax === tMin ? iw / 2 : (t - tMin) / (tMax - tMin) * iw);
    const y = v => pad.t + ih - (v - min) / (max - min) * ih;

    const line = pts.map((p, i) => (i ? 'L' : 'M') + x(p.t).toFixed(1) + ' ' + y(p.v).toFixed(1)).join(' ');
    const area = `M${x(pts[0].t).toFixed(1)} ${(pad.t + ih).toFixed(1)} ` +
      pts.map(p => 'L' + x(p.t).toFixed(1) + ' ' + y(p.v).toFixed(1)).join(' ') +
      ` L${x(pts[pts.length - 1].t).toFixed(1)} ${(pad.t + ih).toFixed(1)} Z`;

    const gridY = [0, 0.25, 0.5, 0.75, 1].map(f => {
      const val = min + (max - min) * (1 - f), yy = pad.t + ih * f;
      return `<line x1="${pad.l}" y1="${yy.toFixed(1)}" x2="${W - pad.r}" y2="${yy.toFixed(1)}" stroke="#e4e9ee"/>
              <text x="${pad.l - 8}" y="${(yy + 3).toFixed(1)}" text-anchor="end" font-size="10" fill="#5f7183">${fmtL(val)}</text>`;
    }).join('');

    const dots = pts.map(p =>
      `<circle cx="${x(p.t).toFixed(1)}" cy="${y(p.v).toFixed(1)}" r="3.2" fill="${STATUS_COLOR[p.s] || '#2e9b4e'}">
         <title>${new Date(p.t).toLocaleString()} — ${fmtL(p.v)} (${p.s})</title></circle>`).join('');

    const fmtD = t => { const d = new Date(t); return `${d.getDate()}/${d.getMonth() + 1}`; };

    return `<svg viewBox="0 0 ${W} ${H}" width="100%" preserveAspectRatio="xMidYMid meet" class="matg-chart" role="img" aria-label="Stock trend">
      ${gridY}
      <path d="${area}" fill="rgba(46,155,78,.12)" stroke="none"/>
      <path d="${line}" fill="none" stroke="#2e9b4e" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
      ${dots}
      <text x="${pad.l}" y="${H - 8}" font-size="10" fill="#5f7183">${fmtD(tMin)}</text>
      <text x="${W - pad.r}" y="${H - 8}" text-anchor="end" font-size="10" fill="#5f7183">${fmtD(tMax)}</text>
    </svg>`;
  }

  /* -------------------------------- pane -------------------------------- */
  async function pane(d) {
    const id = d.site.id;
    const [readings, rec] = await Promise.all([
      api(`/api/depots/${id}/manual-readings?limit=500`),
      api(`/api/depots/${id}/reconciliation`),
    ]);
    const tanks = d.tanks || [];
    if (!chartTank || !tanks.some(t => t.id === chartTank)) chartTank = tanks[0] ? tanks[0].id : null;
    const chartRows = readings.filter(r => r.tank_id === chartTank);

    const write = canWrite();
    const tankOpts = tanks.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('');

    const form = write ? `
      <div class="matg-form card-lite">
        <div class="sec2">New reading</div>
        <div class="f2">
          <div class="fld"><label>Tank</label><select id="maTank">${tankOpts}</select></div>
          <div class="fld"><label>Reading date/time</label><input id="maAt" type="datetime-local"></div>
        </div>
        <div class="f4">
          <div class="fld"><label>Opening (Litres)</label><input id="maOpen" type="number" min="0" step="1" value="0"></div>
          <div class="fld"><label>Received (Litres)</label><input id="maRecv" type="number" min="0" step="1" value="0"></div>
          <div class="fld"><label>Issued (Litres)</label><input id="maIssue" type="number" min="0" step="1" value="0"></div>
          <div class="fld"><label>Current dip (Litres)</label><input id="maCurr" type="number" min="0" step="1" value="0"></div>
        </div>
        <div class="matg-calc" id="maCalc"></div>
        <div class="f4">
          <div class="fld"><label>Water (mm)</label><input id="maWater" type="number" step="0.1" placeholder="opt"></div>
          <div class="fld"><label>Temp (°C)</label><input id="maTemp" type="number" step="0.1" placeholder="opt"></div>
          <div class="fld"><label>Density</label><input id="maDens" type="number" step="0.001" placeholder="opt"></div>
          <div class="fld"><label>&nbsp;</label><input id="maRemarks" placeholder="Remarks (opt)"></div>
        </div>
        <div class="matg-actions">
          <button class="mini" id="maDraft">Save draft</button>
          <button class="btn primary" id="maSubmit">Submit for verification</button>
        </div>
      </div>` : '';

    const recRows = rec.map(r => {
      const v = r.variance_l;
      const cls = v == null ? '' : (Math.abs(v) < 1 ? 'ok' : (v < 0 ? 'bad' : 'warn'));
      return `<tr>
        <td><b>${esc(r.tank)}</b></td>
        <td class="n">${r.expected_stock_l == null ? '—' : fmtL(r.expected_stock_l)}</td>
        <td class="n">${r.current_stock_l == null ? '—' : fmtL(r.current_stock_l)}</td>
        <td class="n matg-var ${cls}">${v == null ? '—' : (v > 0 ? '+' : '') + fmtL(v)}</td>
        <td>${r.reading_at ? ago(r.reading_at) : '<span class="pill">no verified reading</span>'}</td>
      </tr>`;
    }).join('');

    const histRows = readings.length ? readings.map(r => {
      const canVerify = write && r.status === 'submitted';
      const canSubmit = write && r.status === 'draft';
      const canCorrect = write && (r.status === 'verified' || r.status === 'submitted');
      const tk = tanks.find(t => t.id === r.tank_id);
      return `<tr>
        <td>${ago(r.reading_at)}</td>
        <td>${esc(tk ? tk.name : ('#' + r.tank_id))}</td>
        <td class="n">${fmtL(r.current_stock_l)}</td>
        <td class="n matg-var ${r.variance_l < 0 ? 'bad' : (r.variance_l > 0 ? 'warn' : 'ok')}">${(r.variance_l > 0 ? '+' : '') + fmtL(r.variance_l)}</td>
        <td><span class="matg-badge" style="--sc:${STATUS_COLOR[r.status]}">${r.status}</span>${r.corrects_id ? `<span class="pill" title="corrects #${r.corrects_id}">↺ correction</span>` : ''}</td>
        <td class="matg-by">${esc(r.entered_by || '')}${r.verified_by ? '<br><small>✓ ' + esc(r.verified_by) + '</small>' : ''}</td>
        <td class="matg-row-actions">
          ${canSubmit ? `<button class="mini" data-ma-submit="${r.id}">Submit</button>` : ''}
          ${canVerify ? `<button class="mini" data-ma-verify="${r.id}">Verify</button>` : ''}
          ${canCorrect ? `<button class="mini" data-ma-correct="${r.id}">Correct</button>` : ''}
        </td>
      </tr>`;
    }).join('') : '<tr><td colspan="7"><div class="empty" style="padding:16px">No manual readings yet.</div></td></tr>';

    return `
      <div class="warnbox matg-note">🛢️ <b>Manual ATG</b> — this depot has no automatic gauging. Enter dips by hand;
        the latest <b>verified</b> reading drives the dashboard and is labelled <b>source: manual</b>.</div>
      ${form}
      <div class="sec">Stock trend
        <select id="maChartTank" class="matg-inline-sel">${tanks.map(t =>
          `<option value="${t.id}" ${t.id === chartTank ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select>
      </div>
      <div id="maChart">${trendChart(chartRows)}</div>
      <div class="sec">Reconciliation <span class="pill">expected vs entered</span></div>
      <table class="tbl matg-tbl">
        <thead><tr><th>Tank</th><th class="n">Expected (book)</th><th class="n">Entered (dip)</th><th class="n">Variance</th><th>When</th></tr></thead>
        <tbody>${recRows || '<tr><td colspan="5"><div class="empty">No tanks.</div></td></tr>'}</tbody>
      </table>
      <div class="sec">Reading history (${readings.length})</div>
      <table class="tbl matg-tbl">
        <thead><tr><th>When</th><th>Tank</th><th class="n">Current</th><th class="n">Var.</th><th>Status</th><th>By</th><th></th></tr></thead>
        <tbody>${histRows}</tbody>
      </table>`;
  }

  /* -------------------------------- bind -------------------------------- */
  function recalc() {
    const el = document.getElementById('maCalc');
    if (!el) return;
    const expected = num($v('maOpen')) + num($v('maRecv')) - num($v('maIssue'));
    const variance = num($v('maCurr')) - expected;
    const cls = Math.abs(variance) < 1 ? 'ok' : (variance < 0 ? 'bad' : 'warn');
    el.innerHTML = `Expected (book) <b>${fmtL(expected)}</b> · Variance
      <b class="matg-var ${cls}">${variance > 0 ? '+' : ''}${fmtL(variance)}</b>`;
  }
  const $v = id => { const e = document.getElementById(id); return e ? e.value : ''; };

  function collect() {
    return {
      tank_id: +$v('maTank'),
      opening_stock_l: num($v('maOpen')), received_l: num($v('maRecv')),
      issued_l: num($v('maIssue')), current_stock_l: num($v('maCurr')),
      water_mm: optNum($v('maWater')), temperature_c: optNum($v('maTemp')), density: optNum($v('maDens')),
      reading_at: $v('maAt') ? new Date($v('maAt')).toISOString() : null,
      remarks: $v('maRemarks').trim(),
    };
  }

  async function save(submit, d) {
    const body = collect();
    if (!body.tank_id) return toast('Choose a tank.', true);
    body.submit = submit;
    try {
      await api(`/api/depots/${d.site.id}/manual-readings`, { method: 'POST', json: body });
      toast(submit ? 'Reading submitted for verification.' : 'Draft saved.');
      await paintDrawer();
    } catch (e) { toast(esc(e.message), true); }
  }

  function correctModal(id, d) {
    modal('Correct reading #' + id, `
      <p class="hint-sm">A correction creates a new linked reading. The original stays in history and is
      marked <b>corrected</b> once this is verified.</p>
      <div class="f4">
        <div class="fld"><label>Opening (Litres)</label><input id="cOpen" type="number" min="0" value="0"></div>
        <div class="fld"><label>Received (Litres)</label><input id="cRecv" type="number" min="0" value="0"></div>
        <div class="fld"><label>Issued (Litres)</label><input id="cIssue" type="number" min="0" value="0"></div>
        <div class="fld"><label>Current dip (Litres)</label><input id="cCurr" type="number" min="0" value="0"></div>
      </div>
      <div class="fld" style="margin-bottom:0"><label>Reason / remarks</label><input id="cRemarks" placeholder="Why the correction?"></div>`,
      `<button class="mini" data-close>Cancel</button>
       <button class="btn primary" id="mSave">Propose correction</button>`);
    document.getElementById('mSave').onclick = async () => {
      const body = {
        opening_stock_l: num($v('cOpen')), received_l: num($v('cRecv')),
        issued_l: num($v('cIssue')), current_stock_l: num($v('cCurr')),
        remarks: $v('cRemarks').trim(),
      };
      try {
        await api(`/api/manual-readings/${id}/correct`, { method: 'POST', json: body });
        closeModal(); toast('Correction proposed — verify it to apply.');
        await paintDrawer();
      } catch (e) { toast(esc(e.message), true); }
    };
  }

  function bind(d) {
    const b = document.getElementById('dwBody');
    if (!b) return;

    ['maOpen', 'maRecv', 'maIssue', 'maCurr'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.oninput = recalc;
    });
    recalc();

    const draft = document.getElementById('maDraft');
    if (draft) draft.onclick = () => save(false, d);
    const submit = document.getElementById('maSubmit');
    if (submit) submit.onclick = () => save(true, d);

    const sel = document.getElementById('maChartTank');
    if (sel) sel.onchange = () => { chartTank = +sel.value; paintDrawer(); };

    b.querySelectorAll('[data-ma-submit]').forEach(el => el.onclick = () => act(`/api/manual-readings/${el.dataset.maSubmit}/submit`, 'Submitted.'));
    b.querySelectorAll('[data-ma-verify]').forEach(el => el.onclick = () => act(`/api/manual-readings/${el.dataset.maVerify}/verify`, 'Verified — now driving the dashboard.'));
    b.querySelectorAll('[data-ma-correct]').forEach(el => el.onclick = () => correctModal(+el.dataset.maCorrect, d));
  }

  async function act(path, msg) {
    try { await api(path, { method: 'POST' }); toast(msg); await paintDrawer(); }
    catch (e) { toast(esc(e.message), true); }
  }

  window.ManualATG = { pane, bind };
})();
