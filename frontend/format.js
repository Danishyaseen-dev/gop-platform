/* ==========================================================================
   format.js — the SINGLE source of truth for number & quantity formatting.
   Loaded before app.js.

   UNITS: storage, calculations and the API are all in LITRES; the DISPLAY
   unit is KL (kilolitres, 1 KL = 1,000 L). Formatters here take litres in and
   render KL out — presentation only, no stored value changes. Percentages
   (levels/utilisation) stay % and are never mixed with KL in one figure.
   ========================================================================== */
'use strict';

const nf = new Intl.NumberFormat('en-US');
const nfKL = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

// Canonical fuel quantity display. Input LITRES -> "25 KL", "18.45 KL",
// "350,200 KL" (thousands separators, up to 2 sensible decimals).
const fmtL = n => nfKL.format((Number(n) || 0) / 1000) + ' KL';

// Alias kept so any stray call site still renders the same canonical unit.
const fmtKL = fmtL;

// Percentages — for levels, utilisation, health. Distinct from litres by design.
const fmtPct = (n, d = 1) => (Number(n) || 0).toFixed(d) + '%';

// Namespaced alias for new code. `quantity` takes litres, displays KL.
const Fmt = {
  number: n => nf.format(Math.round(Number(n) || 0)),
  quantity: fmtL,
  litres: fmtL,
  pct: fmtPct,
};
