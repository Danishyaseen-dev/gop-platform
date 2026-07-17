/* ==========================================================================
   format.js — the SINGLE source of truth for number & quantity formatting.
   Loaded before app.js. Every fuel quantity is Litres with thousands
   separators; percentages (levels/utilisation) stay % and are never mixed
   with L in the same figure.
   ========================================================================== */
'use strict';

const nf = new Intl.NumberFormat('en-US');

// Canonical fuel quantity: full thousands separators + unit  ->  "25,000 L"
const fmtL = n => nf.format(Math.round(Number(n) || 0)) + ' L';

// DEPRECATED alias. Fuel quantities are ALWAYS shown in full Litres — never
// abbreviated to "37.99M L" / "25k L". Kept only so any stray call site still
// renders correct Litres rather than a different unit.
const fmtKL = fmtL;

// Percentages — for levels, utilisation, health. Distinct from litres by design.
const fmtPct = (n, d = 1) => (Number(n) || 0).toFixed(d) + '%';

// Namespaced alias for new code.
const Fmt = {
  number: n => nf.format(Math.round(Number(n) || 0)),
  litres: fmtL,
  pct: fmtPct,
};
