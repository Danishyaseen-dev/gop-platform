/* ==========================================================================
   dialog.js — reusable dialog system.

   Features: centre fade+scale in/out, draggable by header, minimise / maximise,
   ESC to close, Enter to confirm, singleton (one dialog — reopening replaces it,
   so no duplicates), optional auto-close on success, mobile-responsive.

   Backward compatible: it (re)defines the global `modal(title, body, foot, opts)`
   and `closeModal()` that the existing modals already call, so product / tank /
   reassign / transaction / correction dialogs keep working with no behaviour
   change. A richer `Dialog.open({...})` is also exposed for new code.
   ========================================================================== */
'use strict';

(function () {
  const $ = id => document.getElementById(id);
  let currentKey = null;
  let drag = null;

  const root = () => $('modal');
  const box = () => $('mBox');

  function resetState() {
    const b = box();
    b.classList.remove('minimised', 'maximised');
    b.style.transform = '';       // clear any drag offset
    b.style.left = b.style.top = '';
  }

  function open(opts = {}) {
    const { key = null, title = '', body = '', footer = '', onConfirm = null,
            autoClose = false } = opts;

    // singleton: reopening just replaces content (never stacks duplicates)
    currentKey = key;
    $('mTitle').innerHTML = title;
    $('mBody').innerHTML = body;
    $('mFoot').innerHTML = footer;
    resetState();
    root().classList.add('open');

    // focus the first sensible field
    requestAnimationFrame(() => {
      const f = $('mBody').querySelector('input,select,textarea,button');
      if (f) try { f.focus(); } catch (_) {}
    });

    // richer API: wire a confirm handler onto #mSave if provided
    if (onConfirm) {
      const btn = $('mSave');
      if (btn) btn.onclick = async () => {
        const ok = await onConfirm();
        if (autoClose && ok !== false) close();
      };
    }
    return { close, el: box() };
  }

  function close(key) {
    if (key && key !== currentKey) return;   // don't close someone else's dialog
    currentKey = null;
    root().classList.remove('open');
  }

  const isOpen = () => root().classList.contains('open');

  /* -------- window controls -------- */
  function wireControls() {
    $('mClose').onclick = () => close();
    $('mMin').onclick = () => {
      const b = box();
      b.classList.toggle('minimised');
      if (b.classList.contains('minimised')) b.classList.remove('maximised');
    };
    $('mMax').onclick = () => {
      const b = box();
      b.classList.toggle('maximised');
      if (b.classList.contains('maximised')) { b.classList.remove('minimised'); b.style.transform = ''; }
    };
  }

  /* -------- drag by header -------- */
  function wireDrag() {
    const head = $('mHead');
    const start = (px, py) => {
      const b = box();
      if (b.classList.contains('maximised')) return;
      const r = b.getBoundingClientRect();
      drag = { dx: px - r.left, dy: py - r.top };
      b.classList.add('dragging');
    };
    const move = (px, py) => {
      if (!drag) return;
      const b = box();
      // switch to absolute positioning driven by left/top
      b.style.left = (px - drag.dx) + 'px';
      b.style.top = (py - drag.dy) + 'px';
      b.style.transform = 'none';
      b.style.position = 'fixed';
      b.style.margin = '0';
    };
    const end = () => { if (drag) { drag = null; box().classList.remove('dragging'); } };

    head.addEventListener('mousedown', e => {
      if (e.target.closest('.mbox-ctrl')) return;   // clicking a control isn't a drag
      e.preventDefault(); start(e.clientX, e.clientY);
    });
    window.addEventListener('mousemove', e => move(e.clientX, e.clientY));
    window.addEventListener('mouseup', end);
    // touch
    head.addEventListener('touchstart', e => {
      if (e.target.closest('.mbox-ctrl')) return;
      const t = e.touches[0]; start(t.clientX, t.clientY);
    }, { passive: true });
    window.addEventListener('touchmove', e => { if (drag) { const t = e.touches[0]; move(t.clientX, t.clientY); } }, { passive: true });
    window.addEventListener('touchend', end);
  }

  /* -------- keyboard: ESC closes, Enter confirms -------- */
  function wireKeys() {
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        if (isOpen()) { close(); e.stopPropagation(); }
        else if (typeof closeDrawer === 'function') closeDrawer();
        return;
      }
      if (e.key === 'Enter' && isOpen()) {
        const tag = (e.target.tagName || '').toLowerCase();
        if (tag === 'textarea') return;                 // allow newlines
        const btn = $('mSave') || box().querySelector('.mf .btn.primary');
        if (btn) { e.preventDefault(); btn.click(); }
      }
    });
  }

  function init() {
    // click on the backdrop (outside the box) closes
    root().addEventListener('mousedown', e => { if (e.target === root()) close(); });
    // any [data-close] control inside the dialog closes it (CSP-safe; replaces
    // the old inline onclick handlers on Cancel buttons)
    root().addEventListener('click', e => { if (e.target.closest('[data-close]')) close(); });
    wireControls();
    wireDrag();
    wireKeys();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  /* -------- generic: make any panel a movable window -------- */
  // Drags `el` by `handle`. Adds `dragged` so the host CSS can drop any
  // transform-based docking animation while the window is free-floating.
  // Call resetDrag(el) to send it back to its docked position.
  function makeDraggable(el, handle, opts = {}) {
    const minWidth = opts.minWidth || 860;   // below this, docking wins — no drag
    let d = null;
    const start = (px, py) => {
      if (window.innerWidth <= minWidth) return;
      const r = el.getBoundingClientRect();
      d = { dx: px - r.left, dy: py - r.top, w: r.width, h: r.height };
      el.classList.add('dragged', 'dragging');
      el.style.position = 'fixed';
      el.style.width = r.width + 'px';
      el.style.height = r.height + 'px';
      el.style.right = 'auto'; el.style.bottom = 'auto'; el.style.margin = '0';
    };
    const move = (px, py) => {
      if (!d) return;
      // keep the window on screen
      const x = Math.min(Math.max(px - d.dx, -d.w + 80), window.innerWidth - 80);
      const y = Math.min(Math.max(py - d.dy, 0), window.innerHeight - 40);
      el.style.left = x + 'px';
      el.style.top = y + 'px';
    };
    const end = () => { if (d) { d = null; el.classList.remove('dragging'); } };

    handle.addEventListener('mousedown', e => {
      if (e.target.closest('button,a,input,select,textarea')) return;
      e.preventDefault(); start(e.clientX, e.clientY);
    });
    window.addEventListener('mousemove', e => move(e.clientX, e.clientY));
    window.addEventListener('mouseup', end);
    handle.addEventListener('touchstart', e => {
      if (e.target.closest('button,a,input,select,textarea')) return;
      const t = e.touches[0]; start(t.clientX, t.clientY);
    }, { passive: true });
    window.addEventListener('touchmove', e => { if (d) { const t = e.touches[0]; move(t.clientX, t.clientY); } }, { passive: true });
    window.addEventListener('touchend', end);
  }

  function resetDrag(el) {
    el.classList.remove('dragged', 'dragging');
    el.style.position = el.style.left = el.style.top = '';
    el.style.right = el.style.bottom = el.style.width = el.style.height = el.style.margin = '';
  }

  /* -------- public + backward-compatible API -------- */
  // Existing signature: modal(title, body, foot) — kept intact.
  window.modal = (title, body, foot, opts = {}) =>
    open({ title, body, footer: foot, ...opts });
  window.closeModal = () => close();
  window.Dialog = { open, close, isOpen, makeDraggable, resetDrag };
})();
